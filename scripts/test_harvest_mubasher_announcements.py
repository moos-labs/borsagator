#!/usr/bin/env python3
"""Offline tests for harvest_mubasher_announcements (fixed synthetic pages)."""
import datetime as dt
import json
import os
import re
import sys
import tempfile

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import harvest_mubasher_announcements as H  # noqa: E402

PASSED = FAILED = 0

# 981p-7: every temporary directory a test makes is recorded and removed when
# that test ends, also when it fails (see _guard and main).
_MADE = []
_real_mkdtemp = tempfile.mkdtemp


# 981ae ae-9: a PARSEABLE pre-cutoff row (DD-Mon-YYYY HH:MM, the format parse_date reads), so a wrong
# narrowing would really drop it; the refusal tests compare the whole archive with this text.
_OLD_ROW_981AE = json.dumps({"id": "1", "date": "01-Mar-2022 09:00", "headline": "old"}) + "\n"


def _poul_block_ok(readme_text):
    """981ad ad-4 / 981ae ae-7: the documented POUL proof is a shell block that allocates OUT with mktemp -d
    (and stops when that fails: "|| exit 1")
    and passes --out "$OUT" to the POUL command, never a committed archive path."""
    for blk in re.findall(r"```sh\n(.*?)```", readme_text, re.S):
        if ("--tickers POUL" in blk and re.search(r'^OUT=\$\(mktemp -d [^)]*\) \|\| exit 1\s*$', blk, re.M)
                and re.search(r'--tickers POUL --out "\$OUT"', blk) and "disclosure_harvest/ann2" not in blk):
            return True
    return False


def _tracked_mkdtemp(*a, **k):
    d = _real_mkdtemp(*a, **k)
    _MADE.append(d)
    return d



_SYMLINK_OK = None


def _can_symlink():
    """981af af-9: probe once, in a temp dir, whether this process can create symlinks (Windows needs a
    privilege or developer mode)."""
    global _SYMLINK_OK
    if _SYMLINK_OK is None:
        import shutil
        d = tempfile.mkdtemp()
        try:
            open(os.path.join(d, "t"), "w").close()
            os.symlink(os.path.join(d, "t"), os.path.join(d, "l"))
            _SYMLINK_OK = True
        except (OSError, NotImplementedError, AttributeError):
            _SYMLINK_OK = False
        finally:
            shutil.rmtree(d, ignore_errors=True)
    return _SYMLINK_OK


class _NoSymlink(Exception):
    pass


def _try_symlink(src, dst, label):
    """981ai ae-7: assertion-level gating. True when the link was created; otherwise the dependent
    assertion is skipped and reported (never silent) and the caller's other assertions still run."""
    if not _can_symlink():
        SKIPPED.append(label)
        print("SKIP (no symlink support):", label)
        return False
    os.symlink(src, dst)
    return True


def _symlink(src, dst, *a, **k):
    if not _can_symlink():
        raise _NoSymlink()
    return os.symlink(src, dst, *a, **k)


SKIPPED = []


def _guard(fn):
    import shutil
    n = len(_MADE)
    try:
        fn()
    except _NoSymlink:
        # 981af af-9: only the assertions after the first symlink need symlink support; the
        # skip is reported, never silent
        SKIPPED.append(fn.__name__)
        print("SKIP (no symlink support): rest of", fn.__name__)
    finally:
        for d in _MADE[n:]:
            shutil.rmtree(d, ignore_errors=True)


def check(name, cond, detail=""):
    global PASSED, FAILED
    if cond:
        PASSED += 1
    else:
        FAILED += 1
        print("FAIL:", name, detail)


class Opener:
    """Stand-in for H._OPENER: .open(req, timeout) calls the given function."""
    def __init__(self, fn):
        self.open = fn


def item(i, date, desc="<div>A<br>B <a href='http://x/a.pdf'>f</a></div>"):
    return {"id": str(i), "headline": " h%d " % i, "date": date, "description": desc}


def fake(pages, search_items=None, calls=None):
    def get(url, **kw):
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
    check("981p-2: harvest_ticker keeps every fetched row; the cutoff is applied after the merge", sorted(rows) == ["5", "6", "7", "8", "9"], str(sorted(rows)))
    check("981k K1: the cutoff does not stop paging: all 3 pages are read, the run ends at isLast",
          m["pages_read"] == 3 and m["stopped"] == "isLast", str(m))
    check("dedup by id within the page", len(rows) == 5)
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
            "order_ok": True, "stopped": "isLast", "undated": 0}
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
    # 981i H9: a sentinel opener stands in for the network; the guard must
    # refuse before it is ever called.
    hits = []
    o_op = H._OPENER
    H._OPENER = Opener(lambda *a, **k: hits.append(a) or (_ for _ in ()).throw(AssertionError("network reached")))
    try:
        H.http_get("http://english.mubasher.info/x")
        ok = False
    except H.Fatal:
        ok = True
    finally:
        H._OPENER = o_op
    check("plain http refused before any request", ok and not hits, str(hits))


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


def test_981b_state_before_archive():
    import contextlib
    import io
    pages = [[item(9, "10-Mar-2023 09:00"), item(8, "15-Feb-2022 09:00")]]
    d = tempfile.mkdtemp()
    state = os.path.join(d, "_state", "POUL.json")
    arch = os.path.join(d, "POUL.jsonl")
    o_get = H.http_get
    H.http_get = fake(pages)
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            rc = H.main(["--tickers", "POUL", "--out", d, "--pause", "0", "--since", "2022-01-01"])
        check("981b: baseline run stores both rows and the old state",
              rc == 0 and len(H.load_existing(arch)) == 2 and json.load(open(state))["since"] == "2022-01-01")
        # a narrower run whose state write fails after the archive is replaced
        o_wa = H.write_atomic
        def wa(path, text):
            if path.endswith(os.path.join("_state", "POUL.json")):
                raise OSError("state write failed")
            return o_wa(path, text)
        H.write_atomic = wa
        try:
            raised = False
            try:
                H.store(d, "POUL", {}, {"symbol": "POUL", "cid": 62, "pages_read": 1, "total_elements": 2,
                                        "order_ok": True, "stopped": "isLast", "undated": 0},
                        dt.datetime(2023, 1, 1))
            except OSError:
                raised = True
        finally:
            H.write_atomic = o_wa
        check("981b: the failed state write surfaces as OSError", raised)
        check("981b: the archive was narrowed", set(H.load_existing(arch)) == {"9"})
        check("981b: no stale completion state survives", not os.path.exists(state))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc2 = H.main(["--tickers", "POUL", "--out", d, "--pause", "0", "--since", "2022-01-01"])
        check("981b: a retry with the old --since is not skipped and restores the older row",
              rc2 == 0 and "skipped" not in buf.getvalue() and set(H.load_existing(arch)) == {"8", "9"}
              and json.load(open(state))["since"] == "2022-01-01", buf.getvalue())
        # successful narrower run keeps the requested cutoff in the state
        with contextlib.redirect_stdout(io.StringIO()):
            rc3 = H.main(["--tickers", "POUL", "--out", d, "--pause", "0", "--since", "2023-01-01", "--force"])
        check("981b: a successful run records the requested since and drops older rows",
              rc3 == 0 and json.load(open(state))["since"] == "2023-01-01" and set(H.load_existing(arch)) == {"9"})
        # an unremovable old state stops the run before the archive is touched
        before = open(arch, "rb").read()
        o_rm = os.remove
        def rm(path, *a, **k):
            if str(path).endswith("POUL.json"):
                raise PermissionError("cannot remove")
            return o_rm(path, *a, **k)
        os.remove = rm
        try:
            raised = False
            try:
                H.store(d, "POUL", {"7": H.to_row(item(7, "01-Mar-2023 09:00"))}, {"symbol": "POUL", "cid": 62,
                        "pages_read": 1, "total_elements": 1, "order_ok": True, "stopped": "isLast", "undated": 0},
                        dt.datetime(2022, 1, 1))
            except OSError:
                raised = True
        finally:
            os.remove = o_rm
        check("981b: an unremovable old state raises before the archive is replaced",
              raised and open(arch, "rb").read() == before and os.path.exists(state))
    finally:
        H.http_get = o_get


def test_981c_order_and_failure():
    import contextlib
    import io
    # F1: order violation on page 0, old item present, qualifying item on page 1
    pages = [[item(9, "10-Mar-2023 09:00"), item(8, "31-Dec-2021 09:00"), item(7, "09-Mar-2023 09:00")],
             [item(6, "08-Mar-2023 09:00")]]
    rows, m = run(pages)
    check("981c F1: after an order violation paging continues past the cutoff page",
          sorted(rows) == ["6", "7", "8", "9"] and m["pages_read"] == 2 and m["order_ok"] is False, str((sorted(rows), m)))
    check("981c F1: the run ends at isLast, not at the cutoff", m["stopped"] == "isLast", str(m))
    # a violation across pages (page 1 newer than page 0) with the old item on page 0
    rows, m = run([[item(9, "10-Mar-2023 09:00")], [item(8, "11-Mar-2023 09:00"), item(7, "31-Dec-2021 09:00")],
                   [item(6, "08-Mar-2023 09:00")]])
    check("981c F1: cross-page violation also keeps paging",
          sorted(rows) == ["6", "7", "8", "9"] and m["pages_read"] == 3 and m["order_ok"] is False, str((sorted(rows), m)))
    # ordered results still stop at the cutoff page
    # 981j I8 / 981k K1: an ordered fixture (page 1 before page 0's last item, page 2 before page 1's), every page read
    rows, m = run([[item(9, "10-Mar-2023 09:00"), item(8, "31-Dec-2021 09:00")], [item(7, "30-Dec-2021 09:00")],
                   [item(6, "29-Dec-2021 09:00")]])
    check("981c F1: ordered results: all pages are read to isLast, only the in-range item is kept",
          m["pages_read"] == 3 and m["stopped"] == "isLast" and m["order_ok"] is True and sorted(rows) == ["6", "7", "8", "9"], str((sorted(rows), m)))
    # violation, never reaching isLast: max_pages still ends the loop (incomplete)
    pg = [[item(9, "10-Mar-2023 09:00"), item(8, "31-Dec-2021 09:00"), item(7, "09-Mar-2023 09:00")]] + \
         [[item(6 - i, "01-Mar-2023 09:00")] for i in range(4)]
    _, m = H.harvest_ticker("POUL", H.BASE, dt.datetime(2022, 1, 1), fake(pg), sleep=lambda s: None, max_pages=2)
    check("981c F1: a violation run is still bounded by max_pages", m["stopped"] == "max_pages" and m["pages_read"] == 2, str(m))
    # F2: an OSError ticker is INCOMPLETE, exit 3, no state, later tickers still run
    d = tempfile.mkdtemp()
    base_get = fake([[item(1, "01-Mar-2023 09:00")]])
    def get(url, **kw):
        if "query=BAD" in url:
            raise OSError("network down")
        return base_get(url)
    o_get = H.http_get
    H.http_get = get
    try:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = H.main(["--tickers", "BAD,POUL", "--out", d, "--pause", "0"])
        out = buf.getvalue()
        check("981c F2: a failed ticker returns exit 3", rc == 3, out)
        check("981c F2: the failed ticker is in the INCOMPLETE summary", "INCOMPLETE tickers (1): BAD" in out, out)
        check("981c F2: no state or archive for the failed ticker",
              not os.path.exists(os.path.join(d, "_state", "BAD.json")) and not os.path.exists(os.path.join(d, "BAD.jsonl")))
        check("981c F2: the remaining ticker is still stored",
              os.path.exists(os.path.join(d, "POUL.jsonl")) and os.path.exists(os.path.join(d, "_state", "POUL.json")))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc2 = H.main(["--tickers", "POUL", "--out", d, "--pause", "0"])
        check("981c F2: an all-good run still returns 0", rc2 == 0, buf.getvalue())
    finally:
        H.http_get = o_get


def test_981d_store_failure_continues():
    import contextlib
    import io
    import json
    base_get = fake([[item(1, "01-Mar-2023 09:00")]],
                    search_items=[{"id": 11, "symbol": "AAA", "market": "CASE"},
                                  {"id": 12, "symbol": "BBB", "market": "CASE"},
                                  {"id": 13, "symbol": "CCC", "market": "CASE"}])
    o_get, o_rm, o_fs, o_wa = H.http_get, os.remove, H._fsync_dir, H.write_atomic
    H.http_get = base_get
    def scenario(kind):
        d = tempfile.mkdtemp()
        os.makedirs(os.path.join(d, "_state"))
        old_state = os.path.join(d, "_state", "AAA.json")
        old_arch = os.path.join(d, "AAA.jsonl")
        with open(old_state, "w") as f:
            json.dump({"since": "2022-01-01", "stopped": "reached before --since", "base": H.BASE, "cid": 11}, f)   # 981m: carries its source; 981x: same cutoff = an ordinary refresh (a legacy state with a LATER run cutoff is refused, 981ap-2)
        with open(old_arch, "w") as f:
            f.write('{"id": "7", "date": "05-Mar-2023 09:00"}\n')
        fs_state = {"n": 0}
        def rm(path, *a, **k):
            if kind == "remove" and str(path).endswith(os.path.join("_state", "AAA.json")):
                raise PermissionError("unremovable")
            return o_rm(path, *a, **k)
        def fsd(path, *a, **k):
            if kind == "fsync" and os.path.basename(str(path)) == "_state":
                fs_state["n"] += 1
                if fs_state["n"] == 2:      # 981r r-3: the 1st _state fsync is now the source record's write; the 2nd follows the marker removal
                    raise OSError("fsync failed")
            return o_fs(path, *a, **k)
        def wa(path, text, *a, **k):
            if kind == "write" and os.path.basename(str(path)) == "AAA.jsonl":
                raise OSError("disk full")
            return o_wa(path, text, *a, **k)
        os.remove, H._fsync_dir, H.write_atomic = rm, fsd, wa
        table = os.path.join(d, "table.tsv")
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                rc = H.main(["--tickers", "AAA,BBB,CCC", "--out", d, "--pause", "0", "--since", "2022-01-01", "--table", table])
        finally:
            os.remove, H._fsync_dir, H.write_atomic = o_rm, o_fs, o_wa
        return d, rc, buf.getvalue(), table, old_state, old_arch
    try:
        for kind in ("remove", "fsync", "write"):
            d, rc, out, table, old_state, old_arch = scenario(kind)
            check("981d %s: a store failure returns exit 3 instead of a traceback" % kind, rc == 3, out)
            check("981d %s: the failed ticker is in the INCOMPLETE summary" % kind, "INCOMPLETE tickers (1): AAA" in out, out)
            check("981d %s: later tickers are still stored" % kind,
                  all(os.path.exists(os.path.join(d, t + ".jsonl")) and os.path.exists(os.path.join(d, "_state", t + ".json"))
                      for t in ("BBB", "CCC")), out)
            check("981d %s: the count table is still written" % kind, os.path.exists(table), out)
            if kind == "remove":
                check("981d remove: archive untouched and old state kept (state invalidation precedes the archive replace)",
                      open(old_arch).read() == '{"id": "7", "date": "05-Mar-2023 09:00"}\n' and os.path.exists(old_state))
            else:
                check("981d %s: no completion state survives for the failed ticker" % kind,
                      not os.path.exists(old_state), out)
    finally:
        H.http_get, os.remove, H._fsync_dir, H.write_atomic = o_get, o_rm, o_fs, o_wa


def test_981e_state_read_and_truncated_body():
    import contextlib
    import http.client
    import io
    # F1: an unreadable state file marks the ticker incomplete, later tickers run
    d = tempfile.mkdtemp()
    os.makedirs(os.path.join(d, "_state"))
    since = "2022-01-01"
    for sym, body in (("AAA", json.dumps({"since": since, "base": H.BASE})), ("CCC", json.dumps({"since": since, "base": H.BASE, "stopped": "isLast"})),
                      ("DDD", "{not json")):
        with open(os.path.join(d, "_state", sym + ".json"), "w") as f:
            f.write(body)
    open(os.path.join(d, "CCC.jsonl"), "w").write('{"id": "77", "date": "05-Mar-2023 09:00"}\n')   # 981h H10: skip needs the archive
    syms = [{"id": 10 + i, "symbol": t, "market": "CASE"} for i, t in enumerate(("AAA", "BBB", "CCC", "DDD"))]
    get = fake([[item(1, "01-Mar-2023 09:00")]], search_items=syms)
    real_open, o_get = H.__dict__.get("open"), H.http_get

    def fake_open(path, *a, **k):
        if str(path).endswith(os.path.join("_state", "AAA.json")) and (not a or "r" in a[0]):
            raise PermissionError(13, "Permission denied", str(path))
        return open(path, *a, **k)
    H.open, H.http_get = fake_open, get
    try:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = H.main(["--tickers", "AAA,BBB,CCC,DDD", "--since", since, "--out", d, "--pause", "0"])
        out = buf.getvalue()
    finally:
        if real_open is None:
            del H.open
        else:
            H.open = real_open
        H.http_get = o_get
    check("981e F1: unreadable state returns exit 3 not a traceback", rc == 3, out)
    check("981e F1: INCOMPLETE summary lists the unreadable-state ticker", "INCOMPLETE tickers (1): AAA" in out, out)
    check("981e F1: later ticker BBB still processed", os.path.exists(os.path.join(d, "BBB.jsonl")), out)
    check("981e F1: unreadable ticker AAA is not harvested", not os.path.exists(os.path.join(d, "AAA.jsonl")))
    check("981e F1: readable matching state still skipped", "CCC: skipped" in out and open(os.path.join(d, "CCC.jsonl")).read() == '{"id": "77", "date": "05-Mar-2023 09:00"}\n', out)
    check("981e F1: corrupt-but-readable state is re-harvested", os.path.exists(os.path.join(d, "DDD.jsonl")), out)

    # F2: truncated body (IncompleteRead) follows the retry flow
    class Resp:
        def __init__(self, fail):
            self.fail = fail

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            if self.fail:
                raise http.client.IncompleteRead(b"{", 10)
            return b'{"ok": 1}'
    o_open = H._OPENER
    seq = [True, False]
    H._OPENER = Opener(lambda req, timeout=30: Resp(seq.pop(0)))
    sleeps = []
    try:
        r = H.http_get("https://x/y", sleep=sleeps.append)
    finally:
        H._OPENER = o_open
    check("981e F2: a retry after truncation succeeds", r == {"ok": 1} and len(sleeps) == 1, str((r, sleeps)))
    n = []
    H._OPENER = Opener(lambda req, timeout=30: (n.append(1), Resp(True))[1])
    try:
        H.http_get("https://x/y", sleep=lambda t: None)
        err = None
    except OSError as e:
        err = str(e)
    finally:
        H._OPENER = o_open
    check("981e F2: repeated truncation gives OSError giving up after 3 tries",
          err is not None and err.startswith("giving up on https://x/y") and len(n) == 3, str((err, n)))
    # ticker incomplete through main
    d2 = tempfile.mkdtemp()
    H._OPENER = Opener(lambda req, timeout=30: Resp(True))
    o_get2 = H.http_get
    H.http_get = lambda u, **k: o_get2(u, sleep=lambda t: None)
    try:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = H.main(["--tickers", "AAA,BBB", "--out", d2, "--pause", "0"])
        out = buf.getvalue()
    finally:
        H._OPENER, H.http_get = o_open, o_get2
    check("981e F2: exhausted truncation returns exit 3, no traceback", rc == 3, out)
    check("981e F2: both tickers listed INCOMPLETE (batch not aborted)", "INCOMPLETE tickers (2): AAA, BBB" in out, out)


def test_981f_malformed_payloads():
    import contextlib
    import io
    since = dt.datetime(2022, 1, 1)
    good_search = [{"id": 10, "symbol": "AAA", "market": "CASE"},
                   {"id": 11, "symbol": "BBB", "market": "CASE"}]

    def raises(fn):
        try:
            fn()
        except H.Malformed:
            return True
        except Exception:
            return False
        return False
    # G1: malformed search payloads and numeric/non-text fields
    base = H.BASE
    for name, resp in (("list", []), ("null", None), ("data list", {"data": []}),
                       ("no data", {"error": "x"}),
                       ("companies list", {"data": {"companies": []}}),
                       ("items str", {"data": {"companies": {"items": "x"}}}),
                       ("item not object", {"data": {"companies": {"items": [1]}}})):
        check("981f G1: search %s is Malformed" % name,
              raises(lambda r=resp: H.lookup_cid("AAA", base, lambda u: r)))
    check("981f G1: valid empty items still means no company",
          H.lookup_cid("AAA", base, lambda u: {"data": {"companies": {"items": []}}}) is None)
    check("981f G1: valid empty companies object still means no company",
          H.lookup_cid("AAA", base, lambda u: {"data": {"companies": {}}}) is None)
    check("981f G1: valid hit still resolves",
          H.lookup_cid("AAA", base, lambda u: {"data": {"companies": {"items": good_search}}}) == 10)
    check("981f G1: numeric headline is Malformed",
          raises(lambda: H.to_row({"id": 1, "headline": 5, "description": "x"})))
    check("981f G1: non-string description is Malformed",
          raises(lambda: H.to_row({"id": 1, "headline": "h", "description": ["x"]})))
    check("981f G1: non-string date is Malformed",
          raises(lambda: H.to_row({"id": 1, "headline": "h", "date": 20230101})))
    check("981f G1: non-object item is Malformed", raises(lambda: H.to_row("x")))
    check("981f G1: null headline and description stay valid",
          H.to_row({"id": 1, "headline": None, "description": None})["headline"] == "")
    # G2: error envelope or missing content is not an empty page
    def page_get(resp):
        def get(u, **kw):
            if "/search/global" in u:
                return {"data": {"companies": {"items": good_search}}}
            return resp
        return get
    for name, resp in (("error envelope", {"error": "temporary failure"}),
                       ("data without content", {"data": {"totalElements": 5}}),
                       ("content null", {"data": {"content": None}}),
                       ("content object", {"data": {"content": {}}}),
                       ("list", []), ("null", None)):
        check("981f G2: page %s is Malformed" % name,
              raises(lambda r=resp: H.harvest_ticker("AAA", base, since, page_get(r), sleep=lambda s: None)))
    rows, meta = H.harvest_ticker("AAA", base, since, page_get({"data": {"content": []}}), sleep=lambda s: None)
    check("981f G2: explicit content [] is a valid empty page",
          rows == {} and meta["stopped"] == "empty page")
    # main: malformed responses go through the failed-ticker path, batch continues
    d = tempfile.mkdtemp()
    ok_page = {"data": {"content": [item(1, "01-Mar-2023 09:00")], "totalElements": 1, "isLast": True}}

    def get(u, **kw):
        if "/search/global" in u:
            return {"data": {"companies": {"items": good_search}}}
        if "/companyProfiles/10/" in u:
            return {"error": "temporary failure"}
        if "/companyProfiles/11/" in u:
            return {"data": {"content": [{"id": 2, "headline": 7, "date": "01-Mar-2023 09:00"}]}}
        return ok_page
    syms = [{"id": 10 + i, "symbol": t, "market": "CASE"} for i, t in enumerate(("AAA", "BBB", "CCC"))]
    o_get = H.http_get
    H.http_get = lambda u, **k: ({"data": {"companies": {"items": syms}}} if "/search/global" in u
                                 else (ok_page if "/companyProfiles/12/" in u else get(u)))
    try:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = H.main(["--tickers", "AAA,BBB,CCC", "--out", d, "--pause", "0"])
        out = buf.getvalue()
    finally:
        H.http_get = o_get
    check("981f G2: error envelope writes no completion state",
          not os.path.exists(os.path.join(d, "_state", "AAA.json")), out)
    check("981f G1: numeric headline writes no completion state",
          not os.path.exists(os.path.join(d, "_state", "BBB.json")), out)
    check("981f: both listed INCOMPLETE and exit 3",
          rc == 3 and "INCOMPLETE tickers (2): AAA, BBB" in out, out)
    check("981f: later ticker CCC still stored", os.path.exists(os.path.join(d, "CCC.jsonl")), out)
    # G3: unreadable or non-object state with --table gives a reason-only row
    d = tempfile.mkdtemp()
    os.makedirs(os.path.join(d, "_state"))
    for sym, body in (("AAA", "{}"), ("BBB", "[]"), ("CCC", "{not json"),
                      ("DDD", json.dumps({"cid": 5, "total_elements": 3, "pages_read": 1,
                                          "order_ok": True, "undated": 0, "stopped": "isLast"}))):
        with open(os.path.join(d, "_state", sym + ".json"), "w") as f:
            f.write(body)
    # 981h H12: DDD has a real, empty archive (zero rows is then a true count)
    open(os.path.join(d, "DDD.jsonl"), "w").close()
    with open(os.path.join(d, "_state", "EEE.json"), "w") as f:
        json.dump({"cid": 6, "total_elements": 3, "pages_read": 1, "order_ok": True,
                   "undated": 0, "stopped": "isLast"}, f)       # state, no archive
    real_open = H.__dict__.get("open")

    def fake_open(path, *a, **k):
        if str(path).endswith(os.path.join("_state", "AAA.json")) and (not a or "r" in a[0]):
            raise PermissionError(13, "Permission denied", str(path))
        return open(path, *a, **k)
    H.open = fake_open
    try:
        r_a = H.count_row(d, "AAA")
    finally:
        if real_open is None:
            del H.open
        else:
            H.open = real_open
    check("981f G3: unreadable state -> reason-only row",
          r_a.get("stop_reason", "").startswith("state unreadable") and r_a.get("api_total") is None, str(r_a))
    r_b, r_c, r_d = H.count_row(d, "BBB"), H.count_row(d, "CCC"), H.count_row(d, "DDD")
    check("981f G3: list state -> reason-only row",
          r_b["stop_reason"].startswith("state unreadable") and "rows_since_2022" not in r_b, str(r_b))
    check("981f G3: undecodable state -> reason-only row",
          r_c["stop_reason"].startswith("state unreadable") and "rows_since_2022" not in r_c, str(r_c))
    check("981f G3: readable state keeps normal counts",
          r_d["api_total"] == 3 and r_d["rows_since_2022"] == 0 and r_d["stop_reason"] == "isLast", str(r_d))
    r_e = H.count_row(d, "EEE")
    check("981h H12/H10: state without archive -> reason-only row, not zeros",
          r_e["stop_reason"] == "archive missing (state present)" and "rows_since_2022" not in r_e, str(r_e))
    # G3 through main with --table: unreadable AAA, run still writes the table + INCOMPLETE
    d2 = tempfile.mkdtemp()
    os.makedirs(os.path.join(d2, "_state"))
    with open(os.path.join(d2, "_state", "AAA.json"), "w") as f:
        f.write(json.dumps({"since": "2022-01-01", "base": H.BASE}))
    tbl = os.path.join(d2, "t.tsv")
    H.open = lambda path, *a, **k: (_ for _ in ()).throw(PermissionError(13, "denied", str(path))) \
        if str(path).endswith(os.path.join("_state", "AAA.json")) and (not a or "r" in a[0]) else open(path, *a, **k)
    H.http_get = lambda u, **k: {"data": {"companies": {"items": syms}}} if "/search/global" in u else ok_page
    try:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = H.main(["--tickers", "AAA,BBB", "--out", d2, "--pause", "0", "--table", tbl])
        out = buf.getvalue()
    finally:
        del H.open
        H.http_get = o_get
    check("981f G3: table written and INCOMPLETE printed with unreadable state",
          os.path.exists(tbl) and "INCOMPLETE tickers (1): AAA" in out and rc == 3, out)
    # G4: list/null state is corrupt state: re-harvested, batch continues
    d3 = tempfile.mkdtemp()
    os.makedirs(os.path.join(d3, "_state"))
    for sym, body in (("AAA", "[]"), ("BBB", "null"),
                      ("CCC", json.dumps({"since": "2022-01-01", "base": H.BASE, "stopped": "isLast"}))):
        with open(os.path.join(d3, "_state", sym + ".json"), "w") as f:
            f.write(body)
    open(os.path.join(d3, "CCC.jsonl"), "w").write('{"id": "77", "date": "05-Mar-2023 09:00"}\n')   # 981h H10
    H.http_get = lambda u, **k: {"data": {"companies": {"items": syms}}} if "/search/global" in u else ok_page
    try:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = H.main(["--tickers", "AAA,BBB,CCC", "--out", d3, "--pause", "0"])
        out = buf.getvalue()
    finally:
        H.http_get = o_get
    check("981f G4: list state re-harvested", os.path.exists(os.path.join(d3, "AAA.jsonl")), out)
    check("981f G4: null state re-harvested", os.path.exists(os.path.join(d3, "BBB.jsonl")), out)
    check("981f G4: valid matching state still skipped",
          "CCC: skipped" in out and open(os.path.join(d3, "CCC.jsonl")).read() == '{"id": "77", "date": "05-Mar-2023 09:00"}\n', out)
    check("981f G4: run exits 0", rc == 0, out)


def test_981g_fixes():
    import contextlib
    import io
    # H1: an oversized year is an undated stamp, not a crash
    for stamp in ("01-Jan-99999999999999999999 10:00", "01-Jan-2023 99999999999999999999:00",
                  "99999999999999999999-Jan-2023 10:00"):
        try:
            got, raised = H.parse_date(stamp), False
        except OverflowError:
            got, raised = "x", True
        check("981g H1: parse_date(%r) returns None, no OverflowError" % stamp[:24], got is None and not raised)
    check("981g H1: a valid stamp is unchanged", H.parse_date("10-Mar-2023 09:30") == dt.datetime(2023, 3, 10, 9, 30))
    check("981g H1: other bad stamps still None", H.parse_date("garbage") is None and H.parse_date(None) is None)
    rows, m = run([[item(1, "01-Jan-99999999999999999999 10:00"), item(2, "10-Mar-2023 09:00")]])
    check("981g H1: harvest counts the oversized stamp as undated and keeps the dated row",
          m["undated"] == 1 and sorted(rows) == ["2"], str((m, sorted(rows))))
    d = tempfile.mkdtemp()
    o_get = H.http_get
    def get(url, **kw):
        if "/search/global" in url:
            return {"data": {"companies": {"items": [
                {"id": 62, "symbol": "POUL", "market": "CASE"}, {"id": 63, "symbol": "TMGH", "market": "CASE"}]}}}
        cid = url.split("/companyProfiles/")[1].split("/")[0]
        c = [item(1, "01-Jan-99999999999999999999 10:00")] if cid == "62" else [item(5, "10-Mar-2023 09:00")]
        return {"data": {"content": c, "totalElements": 1, "isLast": True}}
    H.http_get = get
    try:
        with contextlib.redirect_stdout(io.StringIO()) as buf:
            rc = H.main(["--tickers", "POUL,TMGH", "--out", d, "--pause", "0"])
    finally:
        H.http_get = o_get
    check("981g H1: one malformed timestamp no longer stops the batch: both tickers stored, exit 0",
          rc == 0 and os.path.exists(os.path.join(d, "_state", "TMGH.json")) and "INCOMPLETE" not in buf.getvalue(), buf.getvalue())

    # H2: one throttle across lookups, pages and ticker transitions
    events = []
    o_sleep = H.time.sleep
    def two_pages(url, **kw):
        if "/search/global" in url:
            events.append("lookup")
            sym = url.split("query=")[1].split("&")[0]
            return {"data": {"companies": {"items": [{"id": 62, "symbol": sym, "market": "CASE"}]}}}
        p = int(url.rsplit("page=", 1)[1])
        events.append("page%d" % p)
        return {"data": {"content": [item(9 - p, "10-Mar-2023 09:00")], "totalElements": 2, "isLast": p == 1}}
    H.http_get = two_pages
    H.time.sleep = lambda s: events.append("sleep%s" % s)
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            rc = H.main(["--tickers", "POUL,TMGH", "--out", tempfile.mkdtemp(), "--pause", "0.7"])
        ev = list(events)
        del events[:]
        with contextlib.redirect_stdout(io.StringIO()):
            H.main(["--tickers", "POUL,TMGH", "--out", tempfile.mkdtemp(), "--pause", "0"])
        ev0 = list(events)
    finally:
        H.http_get, H.time.sleep = o_get, o_sleep
    want = ["lookup", "sleep0.7", "page0", "sleep0.7", "page1", "sleep0.7", "lookup", "sleep0.7", "page0", "sleep0.7", "page1"]
    check("981g H2: a delay precedes every request but the first: lookup, page, terminal page, next ticker's lookup",
          rc == 0 and ev == want, str(ev))
    check("981g H2: --pause 0 disables every delay", "sleep0" not in " ".join(ev0) and not any(e.startswith("sleep") for e in ev0)
          and ev0.count("lookup") == 2 and ev0.count("page1") == 2, str(ev0))
    # unit: Throttle itself, shared object across calls
    log = []
    th = H.Throttle(1.5, sleep=lambda s: log.append(s))
    g = th.wrap(lambda u: u)
    out = [g("a"), g("b"), g("c")]
    check("981g H2: Throttle sleeps before the 2nd and 3rd request only, with the pause", log == [1.5, 1.5] and out == ["a", "b", "c"], str(log))
    th0 = H.Throttle(0, sleep=lambda s: log.append("zero"))
    th0.wrap(lambda u: u)("a"); th0.wrap(lambda u: u)("b")
    check("981g H2: a zero pause never sleeps", "zero" not in log)
    # harvest_ticker without a shared throttle still spaces its own lookup and pages
    got = []
    H.harvest_ticker("POUL", H.BASE, dt.datetime(2022, 1, 1), fake([[item(9, "10-Mar-2023 09:00")], [item(8, "09-Mar-2023 09:00")]]),
                     sleep=lambda s: got.append(s), pause=0.3)
    check("981g H2: a standalone harvest_ticker call sleeps between its lookup and two pages (2 sleeps)", got == [0.3, 0.3], str(got))


def test_981h_fixes():
    import contextlib
    import io
    import urllib.error
    import urllib.request
    # H2: redirect handler refuses http, passes https; the opener carries it
    h = H.HttpsOnlyRedirect()
    req = urllib.request.Request("https://a.example/x")
    try:
        h.redirect_request(req, None, 302, "Found", {}, "http://a.example/y")
        refused = False
    except H.Fatal:
        refused = True
    check("981h H2: redirect to http:// refused", refused)
    ok_req = h.redirect_request(req, None, 302, "Found", {}, "https://a.example/y")
    check("981h H2: redirect to https:// followed", ok_req is not None and ok_req.full_url == "https://a.example/y")
    check("981h H2: http_get's opener carries the https-only handler",
          any(isinstance(x, H.HttpsOnlyRedirect) for x in H._OPENER.handlers))
    # H3: retry sleep honours --pause; pause 0 keeps the plain backoff
    o_open = H._OPENER

    def boom(req, timeout=30):
        raise urllib.error.URLError("down")
    H._OPENER = Opener(boom)
    try:
        for pause in (5, 0):
            sl = []
            try:
                H.http_get("https://x/y", sleep=sl.append, pause=pause)
            except OSError:
                pass
            check("981h H3: pause=%s retry sleeps" % pause,
                  sl == ([5, 5] if pause == 5 else [2, 4]), str(sl))
    finally:
        H._OPENER = o_open
    # H4: matching result needs a usable id
    def look(items):
        return H.lookup_cid("AAA", H.BASE, lambda u: {"data": {"companies": {"items": items}}})
    def malformed(items):
        try:
            look(items)
            return False
        except H.Malformed:
            return True
    check("981h H4: no hits -> None", look([{"id": 1, "symbol": "ZZZ", "market": "CASE"}]) is None and look([]) is None)
    check("981h H4: match without id -> Malformed", malformed([{"symbol": "AAA", "market": "CASE"}]))
    check("981h H4: null / bool / blank id -> Malformed",
          all(malformed([{"id": v, "symbol": "AAA", "market": "CASE"}]) for v in (None, True, "  ")))
    check("981h H4: int and string ids accepted",
          look([{"id": 10, "symbol": "AAA", "market": "CASE"}]) == 10
          and look([{"id": "10", "symbol": "AAA", "market": "CASE"}]) == "10")
    # H5: isLast must be a boolean
    def paged(last):
        def get(u, **kw):
            if "/search/global" in u:
                return {"data": {"companies": {"items": [{"id": 5, "symbol": "AAA", "market": "CASE"}]}}}
            d = {"content": [item(1, "01-Mar-2023 09:00")], "totalElements": 1}
            if last != "absent":
                d["isLast"] = last
            return {"data": d}
        return get
    for bad in ("false", "true", 1, None):
        try:
            H.harvest_ticker("AAA", H.BASE, dt.datetime(2022, 1, 1), paged(bad), sleep=lambda s: None)
            raised = False
        except H.Malformed:
            raised = True
        check("981h H5: isLast %r -> Malformed" % (bad,), raised)
    r, m = H.harvest_ticker("AAA", H.BASE, dt.datetime(2022, 1, 1), paged(True), sleep=lambda s: None)
    check("981h H5: boolean true ends paging", m["stopped"] == "isLast" and len(r) == 1)
    o_get = H.http_get
    d = tempfile.mkdtemp()
    H.http_get = paged("false")
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            rc = H.main(["--tickers", "AAA", "--out", d, "--pause", "0"])
    finally:
        H.http_get = o_get
    check("981h H5: string isLast leaves no state, exit 3",
          rc == 3 and not os.path.exists(os.path.join(d, "_state", "AAA.json")))
    # H6: archive rows validated on load; absent date is undated, not a crash
    d = tempfile.mkdtemp()
    arch = os.path.join(d, "AAA.jsonl")
    lines = ['{"id": "1"}', '{"id": 2, "date": "01-Mar-2023 09:00"}', '{"id": true, "date": "x"}',
             '{"id": "3", "date": 5}', '[1]', '{"date": "01-Mar-2023 09:00"}', 'garbage',
             '{"id": "4", "date": "02-Mar-2023 09:00"}']
    open(arch, "w").write("\n".join(lines) + "\n")
    rej = []
    got = H.load_existing(arch, rej)
    check("981h H6: kept ids are 1, 2 (str), 4", sorted(got) == ["1", "2", "4"], str(sorted(got)))
    check("981h H6: five lines rejected with reasons",
          [n for n, _ in rej] == [3, 4, 5, 6, 7] and rej[1][1] == "date is not a string", str(rej))
    check("981h H6: year_counts survives a row with no date", H.year_counts(got.values()) == {2023: 2})
    os.makedirs(os.path.join(d, "_state"), exist_ok=True)   # 981l F9: the archive's source record
    open(os.path.join(d, "_state", "AAA.source.json"), "w").write('{"cid": 1, "base": null}')
    o, st = H.store(d, "AAA", {}, {"symbol": "AAA", "cid": 1, "pages_read": 1, "total_elements": 1,
                                    "order_ok": True, "stopped": "isLast", "undated": 0},
                    dt.datetime(2022, 1, 1))
    check("981h H6: store over such an archive works and records the rejects",
          len(o) == 3 and st["archive_rejected"] == 5, str(st))
    # H7: archive+state rewrite runs under the per-ticker lock
    if H.fcntl is not None:
        d = tempfile.mkdtemp()
        seen = []
        o_wa = H.write_atomic

        def probe(path, text):
            fd = os.open(os.path.join(d, "_state", "AAA.lock"), os.O_RDWR)
            try:
                H.fcntl.flock(fd, H.fcntl.LOCK_EX | H.fcntl.LOCK_NB)
                seen.append("free")
            except BlockingIOError:
                seen.append("held")
            finally:
                os.close(fd)
            return o_wa(path, text)
        H.write_atomic = probe
        try:
            H.store(d, "AAA", {"1": H.to_row(item(1, "01-Mar-2023 09:00"))},
                    {"symbol": "AAA", "cid": 1, "pages_read": 1, "total_elements": 1,
                     "order_ok": True, "stopped": "isLast", "undated": 0}, dt.datetime(2022, 1, 1))
        finally:
            H.write_atomic = o_wa
        check("981h H7: lock held for the archive, source-record and state writes", seen == ["held", "held", "held"], str(seen))
        fd = os.open(os.path.join(d, "_state", "AAA.lock"), os.O_RDWR)
        try:
            H.fcntl.flock(fd, H.fcntl.LOCK_EX | H.fcntl.LOCK_NB)
            freed = True
        except BlockingIOError:
            freed = False
        finally:
            os.close(fd)
        check("981h H7: lock released after store", freed)
    # H8: directory fsync failing after the state rename leaves no state
    d = tempfile.mkdtemp()
    o_fs, calls = H._fsync_dir, []

    def fsd(path):
        calls.append(path)
        # four directory syncs, in order: old-state removal, source record
        # (981m 981-2 writes it before the archive), archive, completion state
        if len(calls) == 4:
            # the completion-state rename has happened: the state is visible here
            assert os.path.exists(os.path.join(d, "_state", "AAA.json"))
            raise OSError("fsync failed")
        return o_fs(path)
    H._fsync_dir = fsd
    try:
        try:
            H.store(d, "AAA", {"1": H.to_row(item(1, "01-Mar-2023 09:00"))},
                    {"symbol": "AAA", "cid": 1, "pages_read": 1, "total_elements": 1,
                     "order_ok": True, "stopped": "isLast", "undated": 0}, dt.datetime(2022, 1, 1))
            raised = False
        except OSError:
            raised = True
    finally:
        H._fsync_dir = o_fs
    check("981h H8: store raises, archive written, no skippable state left",
          raised and len(calls) == 4 and os.path.exists(os.path.join(d, "AAA.jsonl"))
          and not os.path.exists(os.path.join(d, "_state", "AAA.json")), str(calls))
    # H9: separators / NUL / empty in a ticker are a parser error, nothing created
    base = tempfile.mkdtemp()
    out = os.path.join(base, "o")
    tf = os.path.join(base, "t.txt")
    open(tf, "w").write("OK\nA\\B\n")
    tj = os.path.join(base, "t.json")
    json.dump({"rows": [{"ticker": "X/Y.CA"}]}, open(tj, "w"))
    net = []
    o_get9, o_op9 = H.http_get, H._OPENER
    H.http_get = lambda *a, **k: net.append(a) or (_ for _ in ()).throw(AssertionError("network reached"))
    H._OPENER = Opener(lambda *a, **k: net.append(a) or (_ for _ in ()).throw(AssertionError("network reached")))
    for argv in (["--tickers", "A/../B"], ["--tickers", "@" + tf], ["--tickers-json", tj],
                 ["--tickers", "A\x00B"]):
        try:
            with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
                H.main(argv + ["--out", out])
            code = None
        except SystemExit as e:
            code = e.code
        check("981h H9: %s -> parser error exit 2" % argv[:2], code == 2, str(code))
    H.http_get, H._OPENER = o_get9, o_op9
    check("981i H9: the ticker-validation CLI cases never reached the getter or opener", not net, str(net))
    check("981h H9: nothing created under --out", not os.path.exists(out))
    # H10: state without archive is re-harvested; empty archive is skipped
    d = tempfile.mkdtemp()
    os.makedirs(os.path.join(d, "_state"))
    for sym in ("AAA", "BBB"):
        json.dump({"since": "2022-01-01", "stopped": "isLast", "base": H.BASE}, open(os.path.join(d, "_state", sym + ".json"), "w"))
    open(os.path.join(d, "BBB.jsonl"), "w").close()
    syms = [{"id": 10 + i, "symbol": t, "market": "CASE"} for i, t in enumerate(("AAA", "BBB"))]
    H.http_get = fake([[item(1, "01-Mar-2023 09:00")]], search_items=syms)
    try:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = H.main(["--tickers", "AAA,BBB", "--out", d, "--pause", "0"])
        text = buf.getvalue()
    finally:
        H.http_get = o_get
    check("981h H10: state with missing archive re-harvested, reported missing",
          "AAA: state exists but archive is missing" in text and os.path.getsize(os.path.join(d, "AAA.jsonl")) > 0, text)
    check("981h H10: present (empty) archive skipped",
          "BBB: skipped" in text and os.path.getsize(os.path.join(d, "BBB.jsonl")) == 0 and rc == 0, text)
    # H11: a ticker that failed this run gets a reason-only row despite old state
    d = tempfile.mkdtemp()
    os.makedirs(os.path.join(d, "_state"))
    json.dump({"cid": 1, "total_elements": 9, "pages_read": 1, "order_ok": True, "undated": 0,
               "stopped": "isLast", "since": "2020-01-01"}, open(os.path.join(d, "_state", "AAA.json"), "w"))
    open(os.path.join(d, "AAA.jsonl"), "w").write('{"id": "1", "date": "01-Mar-2023 09:00"}\n')
    tbl = os.path.join(d, "t.tsv")

    def down(u, **k):
        raise OSError("network down")
    H.http_get = down
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            rc = H.main(["--tickers", "AAA", "--out", d, "--pause", "0", "--table", tbl])
    finally:
        H.http_get = o_get
    row = open(tbl).read().splitlines()[1].split("\t")
    check("981h H11: failed ticker row is reason-only (no stale counts)",
          rc == 3 and row[0] == "AAA" and row[4] == "" and row[5] == "" and row[-1].startswith("failed this run: network down"),
          str(row))


def test_981i_fixes():
    import contextlib
    import io
    import re
    here = os.path.dirname(os.path.abspath(__file__))
    # H1: the README section 3 schema is the writer's TABLE_COLS, in order
    txt = open(os.path.join(here, "..", "docs", "disclosure_harvest", "README.md"), encoding="utf-8").read()
    sec = txt.split("## 3.", 1)[1].split("\n## ", 1)[0]
    m = re.search(r"one row per ticker: `([^`]+)`", re.sub(r"\s+", " ", sec))
    cols = [c.strip() for c in m.group(1).split(",")] if m else []
    check("981i H1: README section 3 lists the TABLE_COLS in order", cols == H.TABLE_COLS, str(cols))
    # H2: to_row validates the raw id like load_existing does
    for bad in (" ", True, 1.5, ["a"], {"x": 1}):
        try:
            H.to_row({"id": bad, "date": "01-Mar-2023 09:00"})
            ok = False
        except H.Malformed:
            ok = True
        check("981i H2: to_row refuses malformed id %r" % (bad,), ok)
    check("981i H2: numeric and nonblank string ids stay valid, absent ids stay None",
          H.to_row({"id": 5})["id"] == "5" and H.to_row({"id": "x1"})["id"] == "x1"
          and H.to_row({"id": ""}) is None and H.to_row({}) is None)
    d = tempfile.mkdtemp()
    o_get = H.http_get
    H.http_get = fake([[item(1, "01-Mar-2023 09:00"), {"id": " ", "date": "02-Mar-2023 09:00"}]])
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            rc = H.main(["--tickers", "POUL", "--out", d, "--pause", "0", "--table", os.path.join(d, "t.tsv")])
    finally:
        H.http_get = o_get
    check("981i H2: a blank-string id fails the ticker (exit 3), nothing stored, table has no inflated count",
          rc == 3 and not os.path.exists(os.path.join(d, "_state", "POUL.json")), str(rc))
    # 981j I9: no archive file, and the TSV row is reason-only with blank count fields
    trow = [l.split("\t") for l in open(os.path.join(d, "t.tsv"), encoding="utf-8").read().split("\n") if l.startswith("POUL\t")]
    check("981j I9: POUL.jsonl is absent after the malformed-id failure", not os.path.exists(os.path.join(d, "POUL.jsonl")))
    check("981j I9: the TSV row is reason-only: counts blank, stop_reason names the failure",
          len(trow) == 1 and trow[0][2:10] == [""] * 8 and trow[0][10].startswith("failed this run"), str(trow))
    # H3: unique staging file in the destination dir, removed on failure
    d = tempfile.mkdtemp()
    seen = []
    o_rep = os.replace
    def spy(a, b):
        seen.append(a)
        return o_rep(a, b)
    os.replace = spy
    try:
        H.write_atomic(os.path.join(d, "x.txt"), "1")
        H.write_atomic(os.path.join(d, "x.txt"), "2")
    finally:
        os.replace = o_rep
    check("981i H3: two writes to one path use different staging files in the same directory",
          len(seen) == 2 and seen[0] != seen[1] and all(os.path.dirname(x) == d for x in seen), str(seen))
    def boom(a, b):
        raise OSError("replace failed")
    os.replace = boom
    try:
        try:
            H.write_atomic(os.path.join(d, "y.txt"), "1")
            raised = False
        except OSError:
            raised = True
    finally:
        os.replace = o_rep
    check("981i H3: a failed publish raises and leaves no staging file",
          raised and sorted(os.listdir(d)) == ["x.txt"], str(os.listdir(d)))
    # H4: an id like superscript two sorts without int(); decimal ids still sort numerically
    d = tempfile.mkdtemp()
    with open(os.path.join(d, "AAA.jsonl"), "w", encoding="utf-8") as f:
        for i in ("\u00b2", "2", "abc"):
            f.write(json.dumps({"id": i, "date": "01-Mar-2023 09:00"}, ensure_ascii=False) + "\n")
    os.makedirs(os.path.join(d, "_state"), exist_ok=True)   # 981l F9: the archive's source record
    open(os.path.join(d, "_state", "AAA.source.json"), "w").write('{"cid": 1, "base": null}')
    new = {"10": {"id": "10", "date": "02-Mar-2023 09:00"}, "007": {"id": "007", "date": "02-Mar-2023 09:00"}}
    try:
        ordered, _ = H.store(d, "AAA", new, {"cid": 1, "total_elements": 1, "pages_read": 1, "order_ok": True,
                                             "undated": 0, "stopped": "isLast"}, dt.datetime(2022, 1, 1))
        ids = [r["id"] for r in ordered]
        err = None
    except Exception as e:  # the pre-fix ValueError lands here
        ids, err = [], repr(e)
    check("981i H4: store survives an id whose isdigit() is true but int() raises", err is None, str(err))
    check("981i H4: decimal ids sort numerically (10 before 007 before 2), opaque ids last",
          ids[:3] == ["10", "007", "2"] and set(ids[3:]) == {"\u00b2", "abc"}, str(ids))
    check("981i H4: a huge decimal id sorts without an int conversion limit",
          hasattr(H, "_id_sort_key") and [r["id"] for r in sorted([{"id": "9" * 5000}, {"id": "1" + "0" * 5000}],
                                                                  key=H._id_sort_key, reverse=True)][0] == "1" + "0" * 5000)
    # H5: count_row reads state and archive under the ticker lock
    d = tempfile.mkdtemp()
    with contextlib.redirect_stdout(io.StringIO()):
        o_get = H.http_get
        H.http_get = fake([[item(1, "01-Mar-2023 09:00")]])
        try:
            H.main(["--tickers", "POUL", "--out", d, "--pause", "0"])
        finally:
            H.http_get = o_get
    held = []
    o_lock, o_load = H.read_lock, H.load_existing   # 981j I5: the count path takes the shared read lock
    @contextlib.contextmanager
    def spylock(out_dir, sym):
        held.append(True)
        try:
            yield
        finally:
            held.pop()
    def spyload(path, rejected=None, **kw):     # 981ag: count_row passes require=True
        seen_held.append(bool(held))
        return o_load(path, rejected, **kw)
    seen_held = []
    H.read_lock, H.load_existing = spylock, spyload
    try:
        r = H.count_row(d, "POUL")
    finally:
        H.read_lock, H.load_existing = o_lock, o_load
    check("981i H5: the archive is read while the ticker lock is held", seen_held == [True] and r.get("rows_since_2022") == 1, str((seen_held, r)))
    check("981i H5: a missing out dir is a reason-only row and creates nothing",
          H.count_row(os.path.join(d, "nope"), "POUL")["stop_reason"].startswith("not stored")
          and not os.path.exists(os.path.join(d, "nope")))
    # H6: delimiters and line breaks inside a cell cannot shift columns or rows
    d = tempfile.mkdtemp()
    tbl = os.path.join(d, "t.tsv")
    with contextlib.redirect_stdout(io.StringIO()):
        H.write_table(d, ["A\tB", "C\nD", "E\\F"], tbl, {})
    lines = open(tbl, encoding="utf-8").read().split("\n")
    check("981i H6: every row keeps the column count and the row count is unchanged",
          len(lines) == 5 and lines[4] == "" and all(len(l.split("\t")) == len(H.TABLE_COLS) for l in lines[:4]), str(lines))
    check("981i H6: escapes are backslash-t, backslash-n and a doubled backslash",
          lines[1].split("\t")[0] == "A\\tB" and lines[2].split("\t")[0] == "C\\nD" and lines[3].split("\t")[0] == "E\\\\F", str(lines))
    check("981i H6: numbers and blanks are unchanged", H.tsv_cell(12) == "12" and H.tsv_cell(None) == "" and H.tsv_cell(0) == "0")
    # H7: .CA is stripped only as a suffix
    d = tempfile.mkdtemp()
    tj = os.path.join(d, "t.json")
    json.dump({"rows": [{"ticker": "aaa.ca"}, {"ticker": "AAA.CAX"}, {"ticker": "B.CAB.CA"}]}, open(tj, "w"))
    qs = []
    def g7(url, **kw):
        qs.append(url)
        return {"data": {"companies": {"items": []}}}
    o_get = H.http_get
    H.http_get = g7
    try:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            H.main(["--tickers-json", tj, "--out", os.path.join(d, "o"), "--pause", "0"])
    finally:
        H.http_get = o_get
    out = buf.getvalue()
    check("981i H7: AAA.CA becomes AAA, AAA.CAX is unchanged, only the final .CA is removed",
          "  AAA: no CASE" in out and "  AAA.CAX: no CASE" in out and "  B.CAB: no CASE" in out
          and "tickers requested 3" in out, out)
    # H8: a failed --force refresh keeps the old archive and says another --force is needed
    d = tempfile.mkdtemp()
    o_get = H.http_get
    H.http_get = fake([[item(1, "01-Mar-2023 09:00")]])
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            H.main(["--tickers", "POUL", "--out", d, "--pause", "0"])
        before = open(os.path.join(d, "POUL.jsonl"), encoding="utf-8").read()
        def down(url, **kw):
            raise OSError("network down")
        H.http_get = down
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = H.main(["--tickers", "POUL", "--out", d, "--pause", "0", "--force"])
        out = buf.getvalue()
        buf2 = io.StringIO()
        with contextlib.redirect_stdout(buf2):
            rc2 = H.main(["--tickers", "POUL", "--out", tempfile.mkdtemp(), "--pause", "0"])
    finally:
        H.http_get = o_get
    check("981i H8: the failed refresh is exit 3, the last good archive is untouched",
          rc == 3 and open(os.path.join(d, "POUL.jsonl"), encoding="utf-8").read() == before, str(rc))
    check("981i H8: the output says the refresh needs another --force",
          "needs another --force" in out and "POUL" in out, out)
    # hint is only for a marker a plain run would honour: same --since, archive present
    for label, since_arg, rm_arch in (("a different --since", "2023-01-01", False), ("a missing archive", "2022-01-01", True)):
        d = tempfile.mkdtemp()
        H.http_get = fake([[item(1, "01-Mar-2023 09:00")]])
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                H.main(["--tickers", "POUL", "--out", d, "--pause", "0"])
            if rm_arch:
                os.remove(os.path.join(d, "POUL.jsonl"))
            H.http_get = down
            bufx = io.StringIO()
            with contextlib.redirect_stdout(bufx):
                H.main(["--tickers", "POUL", "--out", d, "--pause", "0", "--force", "--since", since_arg])
        finally:
            H.http_get = o_get
        check("981i H8: no hint with %s (a plain rerun would not skip)" % label,
              "needs another --force" not in bufx.getvalue(), bufx.getvalue())
    check("981i H4: a non-ASCII decimal id is opaque, sorted below ASCII decimal ids",
          H._id_sort_key({"id": "\u0663"}) < H._id_sort_key({"id": "1"}) and H._id_sort_key({"id": "\u0663"}) == H._id_sort_key({"id": "x"}))
    check("981i H8: no hint when no old marker exists", rc2 == 3 and "needs another --force" not in buf2.getvalue(), buf2.getvalue())


def urllib_q(url):
    import urllib.parse as _up
    return _up.parse_qs(_up.urlparse(url).query)["query"][0]


def test_981j_fixes():
    import contextlib
    import io
    import re
    here = os.path.dirname(os.path.abspath(__file__))
    def main_run(argv, get):
        o = H.http_get
        H.http_get = get
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                rc = H.main(argv)
        finally:
            H.http_get = o
        return rc, buf.getvalue()
    # I1: every documented harvest command runs from the repo root; POUL --out is the documented location
    txt = open(os.path.join(here, "..", "docs", "disclosure_harvest", "README.md"), encoding="utf-8").read()
    cmds = [m.group(0) for m in re.finditer(r"[^`\n]*harvest_mubasher_announcements\.py --[^`\n]*", txt)]
    check("981j I1: every harvest command starts with python3 scripts/ (found %d)" % len(cmds),
          len(cmds) >= 3 and all("python3 scripts/harvest_mubasher_announcements.py" in c for c in cmds), str(cmds))
    # 981n N2: this encoded the bug (the documented command wrote into the committed
    # legacy archive, which the store refuses since 981m); it now uses a fresh --out.
    check("981j I1: the POUL proof command writes to a fresh --out, not the committed archive",
          _poul_block_ok(txt) and not any("--tickers POUL --out docs/disclosure_harvest/ann2" in c for c in cmds), str(cmds))
    # I2/I8: a newer item on the page AFTER the first old item is still fetched
    rows, m = run([[item(9, "10-Mar-2023 09:00"), item(8, "31-Dec-2021 09:00")], [item(7, "08-Mar-2023 09:00")]])
    check("981j I2: a cross-page newer item after the cutoff page is fetched and kept, no early stop",
          "7" in rows and m["order_ok"] is False and m["stopped"] == "isLast" and m["pages_read"] == 2, str((sorted(rows), m)))
    # 981k K1: the cycle's counterexample, disorder first showing two pages after the cutoff
    rows, m = run([[item(9, "10-Mar-2023 09:00"), item(8, "31-Dec-2021 09:00")], [item(7, "30-Dec-2021 09:00")],
                   [item(6, "08-Mar-2023 09:00")]])
    check("981k K1: p0/p1/p2: page 2 is fetched and its qualifying item 6 is included, order_ok False",
          m["pages_read"] == 3 and sorted(rows) == ["6", "7", "8", "9"] and m["order_ok"] is False and m["stopped"] == "isLast", str((sorted(rows), m)))
    rows, m = run([[item(9, "10-Mar-2023 09:00"), item(8, "31-Dec-2021 09:00")]])
    check("981j I2: an isLast cutoff page stops as isLast", m["stopped"] == "isLast" and m["pages_read"] == 1, str(m))
    rows, m = run([[item(9, "10-Mar-2023 09:00"), item(8, "31-Dec-2021 09:00")], [item(7, "no date")],
                   [item(6, "08-Mar-2023 09:00")]])
    check("981j I2: an undated page does not establish order, paging goes on and finds the newer item",
          "6" in rows and m["pages_read"] == 3 and m["undated"] == 1 and m["order_ok"] is False, str((sorted(rows), m)))
    # I3: unpaired surrogates
    for k in ("headline", "description", "date"):
        try:
            H.to_row(dict(item(1, "01-Mar-2023 09:00"), **{k: "x\ud800y"}))
            ok = False
        except H.Malformed:
            ok = True
        check("981j I3: to_row refuses an unpaired surrogate in %s" % k, ok)
    d = tempfile.mkdtemp()
    ap_ = os.path.join(d, "POUL.jsonl")
    with open(ap_, "wb") as f:
        f.write(b'{"id": "1", "date": "01-Mar-2023 09:00", "headline": "ok"}\n')
        f.write(b'{"id": "2", "date": "01-Mar-2023 09:00", "headline": "bad \\ud800"}\n')
    rej = []
    got = H.load_existing(ap_, rej)
    check("981j I3: load_existing rejects a row with an unpaired surrogate and reports it",
          sorted(got) == ["1"] and rej == [(2, "invalid Unicode")], str((sorted(got), rej)))
    # store: an unencodable row raises BEFORE the old state is removed
    d = tempfile.mkdtemp()
    meta = {"cid": 62, "total_elements": 1, "pages_read": 1, "order_ok": True, "stopped": "isLast", "undated": 0, "symbol": "POUL"}
    H.store(d, "POUL", {"1": H.to_row(item(1, "01-Mar-2023 09:00"))}, meta, dt.datetime(2022, 1, 1), H.BASE)
    sp = os.path.join(d, "_state", "POUL.json")
    before = (open(sp).read(), open(os.path.join(d, "POUL.jsonl"), "rb").read())
    try:
        H.store(d, "POUL", {"2": {"id": "2", "headline": "x\ud800", "date": "02-Mar-2023 09:00", "text": "", "attachments": []}},
                meta, dt.datetime(2022, 1, 1), H.BASE)
        raised = False
    except UnicodeEncodeError:
        raised = True
    def _snap():
        try:
            return (open(sp).read(), open(os.path.join(d, "POUL.jsonl"), "rb").read())
        except FileNotFoundError:
            return None      # the marker was removed before the failure
    check("981j I3: an unencodable row raises and leaves the marker and archive untouched",
          raised and _snap() == before)
    # I4: no directory means no lock and no read
    d = tempfile.mkdtemp()
    called = []
    o_rl, o_tl, o_rd = H.read_lock, H.ticker_lock, H._count_row_read
    H.read_lock = H.ticker_lock = lambda *a, **k: called.append("lock")
    H._count_row_read = lambda *a, **k: called.append("read")
    try:
        r = H.count_row(os.path.join(d, "nope"), "POUL")
    finally:
        H.read_lock, H.ticker_lock, H._count_row_read = o_rl, o_tl, o_rd
    check("981j I4: a missing out dir returns the absent row with no lock and no read",
          called == [] and r["stop_reason"].startswith("not stored") and not os.path.exists(os.path.join(d, "nope")), str((called, r)))
    # I5: a read-only _state must not abort TSV generation
    if hasattr(os, "geteuid") and os.geteuid() != 0:
        for label in ("unreadable lock file", "read-only _state without a lock file"):
            d = tempfile.mkdtemp()
            rc, _ = main_run(["--tickers", "POUL", "--out", d, "--pause", "0"], fake([[item(1, "01-Mar-2023 09:00")]]))
            lk = os.path.join(d, "_state", "POUL.lock")
            if label.startswith("unreadable"):
                os.chmod(lk, 0)
            else:
                os.remove(lk)
                os.chmod(os.path.join(d, "_state"), 0o555)
            tbl = os.path.join(d, "t.tsv")
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    H.write_table(d, ["POUL"], tbl, {})
                tl = open(tbl, encoding="utf-8").read().splitlines()
                hdr, rec = tl[0].split("\t"), tl[1].split("\t")
                col = dict(zip(hdr, rec))   # 981l F11: assert the named columns, not a bare "\t1\t"
                ok = col.get("rows_since_2022") == "1" and col.get("stop_reason") == "isLast"
            except OSError as e:
                ok = False
            finally:
                os.chmod(os.path.join(d, "_state"), 0o755)
                if os.path.exists(lk):
                    os.chmod(lk, 0o644)
            check("981j I5: write_table still writes real counts with a %s" % label, ok)
    # I6: --since is normalised once, so 2022-1-1 does not refetch on the next run
    d = tempfile.mkdtemp()
    calls = []
    g = fake([[item(1, "01-Mar-2023 09:00")]], calls=calls)
    main_run(["--tickers", "POUL", "--out", d, "--pause", "0", "--since", "2022-1-1"], g)
    n1 = len(calls)
    rc2, out2 = main_run(["--tickers", "POUL", "--out", d, "--pause", "0", "--since", "2022-1-1"], g)
    check("981j I6: a non-canonical --since is skipped on the rerun (no requests)",
          n1 > 0 and len(calls) == n1 and "skipped" in out2 and json.load(open(os.path.join(d, "_state", "POUL.json")))["since"] == "2022-01-01", out2)
    rc3, out3 = main_run(["--tickers", "POUL", "--out", d, "--pause", "0", "--since", "2022-1-1", "--force"], lambda u, **k: (_ for _ in ()).throw(OSError("down")))
    check("981j I6: the stale hint also uses the canonical form",
          "--since 2022-01-01" in out3 and "needs another --force" in out3, out3)
    # I7: the stale hint is shown only for a marker the SAME source would skip
    d = tempfile.mkdtemp()
    main_run(["--tickers", "POUL", "--out", d, "--pause", "0", "--base", "https://a.example/api"], fake([[item(1, "01-Mar-2023 09:00")]]))
    down = lambda u, **k: (_ for _ in ()).throw(OSError("down"))
    _, hs = main_run(["--tickers", "POUL", "--out", d, "--pause", "0", "--force", "--base", "https://a.example/api"], down)
    _, hd = main_run(["--tickers", "POUL", "--out", d, "--pause", "0", "--force", "--base", "https://b.example/api"], down)
    check("981j I7: the stale hint appears for the same source and not for another one",
          "needs another --force" in hs and "needs another --force" not in hd, hs + hd)
    # I7: the state records the source; a different source is not skipped and is not merged
    d = tempfile.mkdtemp()
    calls = []
    g = fake([[item(1, "01-Mar-2023 09:00")]], calls=calls)
    main_run(["--tickers", "POUL", "--out", d, "--pause", "0", "--base", "https://a.example/api"], g)
    st = json.load(open(os.path.join(d, "_state", "POUL.json")))
    check("981j I7: the state records the source", st.get("base") == "https://a.example/api", str(st))
    n1 = len(calls)
    main_run(["--tickers", "POUL", "--out", d, "--pause", "0", "--base", "https://a.example/api"], g)
    check("981j I7: the same source is skipped", len(calls) == n1)
    before = open(os.path.join(d, "POUL.jsonl"), "rb").read()
    g2 = fake([[item(2, "02-Mar-2023 09:00")]], calls=calls)
    rc, out = main_run(["--tickers", "POUL", "--out", d, "--pause", "0", "--base", "https://b.example/api"], g2)
    check("981j I7: another source is not skipped, is refused (exit 3) and the archive is unchanged",
          len(calls) > n1 and rc == 3 and open(os.path.join(d, "POUL.jsonl"), "rb").read() == before, out)
    d2 = tempfile.mkdtemp()
    H.store(d2, "POUL", {"1": H.to_row(item(1, "01-Mar-2023 09:00"))}, meta, dt.datetime(2022, 1, 1), H.BASE)
    try:
        H.store(d2, "POUL", {"2": H.to_row(item(2, "02-Mar-2023 09:00"))}, dict(meta, cid=99), dt.datetime(2022, 1, 1), H.BASE)
        refused = False
    except H.SourceMismatch:
        refused = True
    check("981j I7: store() refuses rows from a different company id", refused
          and [json.loads(l)["id"] for l in open(os.path.join(d2, "POUL.jsonl"), encoding="utf-8")] == ["1"])
    # legacy state without a base: same cid still merges, but a plain run does not skip it
    d3 = tempfile.mkdtemp()
    H.store(d3, "POUL", {"1": H.to_row(item(1, "01-Mar-2023 09:00"))}, meta, dt.datetime(2022, 1, 1), H.BASE)
    sp3 = os.path.join(d3, "_state", "POUL.json")
    legacy = json.load(open(sp3)); legacy.pop("base"); json.dump(legacy, open(sp3, "w"))
    calls = []
    main_run(["--tickers", "POUL", "--out", d3, "--pause", "0"], fake([[item(2, "02-Mar-2023 09:00")]], calls=calls))
    check("981j I7: a legacy state without a base is re-harvested (not skipped) and merges for the same cid",
          len(calls) > 0 and sorted(json.loads(l)["id"] for l in open(os.path.join(d3, "POUL.jsonl"), encoding="utf-8")) == ["1", "2"])
    # main: a UnicodeEncodeError on the store path fails that ticker, later tickers still run
    d = tempfile.mkdtemp()
    o_store = H.store
    def bad_store(out, sym, *a, **k):
        if sym == "AAA":
            raise UnicodeEncodeError("utf-8", "x", 0, 1, "surrogates not allowed")
        return o_store(out, sym, *a, **k)
    H.store = bad_store
    try:
        def two(url, **kw):
            if "/search/global" in url:
                q = urllib_q(url)
                return {"data": {"companies": {"items": [{"id": 10 if q == "AAA" else 11, "symbol": q, "market": "CASE"}]}}}
            return {"data": {"content": [item(1, "01-Mar-2023 09:00")], "totalElements": 1, "isLast": True}}
        rc, out = main_run(["--tickers", "AAA,BBB", "--out", d, "--pause", "0"], two)
    finally:
        H.store = o_store
    check("981j I3: the bad ticker is incomplete (exit 3) and the next ticker is stored",
          rc == 3 and os.path.exists(os.path.join(d, "BBB.jsonl")) and not os.path.exists(os.path.join(d, "AAA.jsonl")), out)


def test_981k_fixes():
    import contextlib
    import io
    # K2 (I10): the skip decision reads state and archive under the ticker lock; the lock is free during the fetch
    d = tempfile.mkdtemp()
    o_get = H.http_get
    H.http_get = fake([[item(1, "01-Mar-2023 09:00")]])
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            H.main(["--tickers", "POUL", "--out", d, "--pause", "0"])
    finally:
        H.http_get = o_get
    held, events = [], []
    o_lock, o_exists, o_isfile = H.read_lock, H.os.path.exists, H.os.path.isfile
    @contextlib.contextmanager
    def spylock(out_dir, sym):
        held.append(sym)
        try:
            yield
        finally:
            held.pop()
    def spyexists(pth):
        if str(pth).endswith("POUL.json") or str(pth).endswith("POUL.jsonl"):
            events.append((os.path.basename(pth), "exists", bool(held)))
        return o_exists(pth)
    def spyisfile(pth):
        # 981ac ac-5: _skip_decision checks the archive with isfile, so both calls are observed
        if str(pth).endswith("POUL.json") or str(pth).endswith("POUL.jsonl"):
            events.append((os.path.basename(pth), "isfile", bool(held)))
        return o_isfile(pth)
    calls = []
    def g(url, **kw):
        calls.append(bool(held))
        return fake([[item(1, "01-Mar-2023 09:00")]])(url)
    H.read_lock = spylock
    H.os.path.exists = spyexists
    H.os.path.isfile = spyisfile
    H.http_get = g
    try:
        with contextlib.redirect_stdout(io.StringIO()) as _b:
            H.main(["--tickers", "POUL", "--out", d, "--pause", "0"])
            n_skip = len(calls)
            first_run_events = list(events)
            H.main(["--tickers", "POUL", "--out", d, "--pause", "0", "--since", "2023-01-01"])
    finally:
        H.read_lock, H.os.path.exists, H.os.path.isfile, H.http_get = o_lock, o_exists, o_isfile, o_get
    skip_events = first_run_events
    check("981k K2: a matching state with an intact archive skips with no request", n_skip == 0, str(calls))
    check("981k K2: the state and archive existence checks of the skip decision run under the lock",
          ("POUL.json", "exists", True) in skip_events and ("POUL.jsonl", "isfile", True) in skip_events
          and all(h for _, _, h in skip_events), str(skip_events))
    check("981k K2: the lock is released before harvest_ticker (no request while it is held)",
          len(calls) > 0 and not any(calls), str(calls))



def test_981l_fixes():
    import contextlib
    import io
    def main_run(argv, get):
        o = H.http_get
        H.http_get = get
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                rc = H.main(argv)
        finally:
            H.http_get = o
        return rc, buf.getvalue()
    meta = {"cid": 1, "total_elements": 1, "pages_read": 1, "order_ok": True, "stopped": "isLast", "undated": 0, "symbol": "AAA"}
    since = dt.datetime(2022, 1, 1)
    # F2/F3/F4: docs and --help state the current paging rule; one pasteable command; no placeholder path
    import re
    here = os.path.dirname(os.path.abspath(__file__))
    txt = open(os.path.join(here, "..", "docs", "disclosure_harvest", "README.md"), encoding="utf-8").read()
    check("981l F2: the README no longer says paging stops after the first page containing an old item",
          "paging stops\n  after the first page" not in txt and "paging stops after the first page" not in txt)
    check("981l F2: the README states the current rule (to isLast or an empty page)",
          "does not stop at the cutoff" in txt and "isLast` or an\n  empty page" in txt)
    check("981l F2: the empty-dir placeholder is replaced by a real path", "<empty dir>" not in txt and "/tmp/poul-full" in txt)
    m = re.search(r"Command \(one line\):\n\n```sh\n(.*?)\n```", txt, re.S)
    check("981l F3: the full-run command is one fenced shell line with all three flags",
          m is not None and "\n" not in m.group(1) and "--tickers-json" in m.group(1) and "--out docs/disclosure_harvest/full/ann2" in m.group(1)
          and "--table docs/disclosure_harvest/full/count_table.tsv" in m.group(1), str(m and m.group(1)))
    check("981l F4: the docstring (the --help text) states the current rule, not early stopping",
          "paging stops after the first page" not in H.__doc__ and "does not stop paging" in H.__doc__ and "max_pages=400" in H.__doc__)
    # F5: no sleep after the final failed attempt
    import urllib.error
    o_open = H._OPENER
    def boom(req, timeout=30):
        raise urllib.error.URLError("down")
    H._OPENER = Opener(boom)
    try:
        sl = []
        try:
            H.http_get("https://x/y", sleep=sl.append, pause=0, retries=3)
        except OSError:
            pass
        check("981l F5: 3 failed attempts sleep twice (between attempts), not after the last", sl == [2, 4], str(sl))
        sl = []
        try:
            H.http_get("https://x/y", sleep=sl.append, pause=0, retries=1)
        except OSError:
            pass
        check("981l F5: a single attempt never sleeps", sl == [], str(sl))
    finally:
        H._OPENER = o_open
    # F6: the id is URL-encoded as one path segment
    calls = []
    g = fake([[item(1, "01-Mar-2023 09:00")]], search_items=[{"id": "a/b?c#d e", "symbol": "POUL", "market": "CASE"}], calls=calls)
    H.harvest_ticker("POUL", H.BASE, since, g, sleep=lambda s: None)
    pages = [u for u in calls if "/companyProfiles/" in u]
    check("981l F6: a reserved-character id is quoted into one path segment",
          len(pages) == 1 and "/companyProfiles/a%2Fb%3Fc%23d%20e/announcements?size=100&page=0" in pages[0], str(pages))
    calls = []
    H.harvest_ticker("POUL", H.BASE, since, fake([[item(1, "01-Mar-2023 09:00")]], calls=calls), sleep=lambda s: None)
    check("981l F6: a plain numeric id is unchanged", any("/companyProfiles/62/announcements?size=100&page=0" in u for u in calls), str(calls))
    try:
        H.lookup_cid("POUL", H.BASE, lambda u: {"data": {"companies": {"items": [{"id": "x\ud800", "symbol": "POUL", "market": "CASE"}]}}})
        bad = False
    except H.Malformed:
        bad = True
    check("981l F6: an id with an unpaired surrogate is Malformed, not a UnicodeEncodeError", bad)
    # F7: totalElements must be an integer
    def with_total(v):
        def get(url, **kw):
            r = fake([[item(1, "01-Mar-2023 09:00")]])(url)
            if "/search/global" not in url:
                r["data"]["totalElements"] = v
            return r
        return get
    for v in ("5", "x\ud800", 1.5, True, None, [1]):
        try:
            H.harvest_ticker("POUL", H.BASE, since, with_total(v), sleep=lambda s: None)
            raised = False
        except H.Malformed:
            raised = True
        check("981l F7: totalElements %r is Malformed" % (v,), raised)
    _, meta7 = H.harvest_ticker("POUL", H.BASE, since, with_total(12), sleep=lambda s: None)
    check("981l F7: an integer totalElements is kept", meta7["total_elements"] == 12, str(meta7))
    d = tempfile.mkdtemp()
    rc, out = main_run(["--tickers", "POUL", "--out", d, "--pause", "0"], with_total("x\ud800"))
    check("981l F7: a surrogate totalElements fails the ticker (exit 3), nothing stored, no crash",
          rc == 3 and not os.path.exists(os.path.join(d, "POUL.jsonl")) and not os.path.exists(os.path.join(d, "_state", "POUL.json")), str((rc, out[-200:])))
    class Ascii(io.StringIO):
        def write(self, s):
            s.encode("ascii")
            return super().write(s)
    a_buf = Ascii()
    with contextlib.redirect_stdout(a_buf):
        H._say("  POUL: cid \u00e9\ud800 rows 1")
    check("981l F7: the status line is printed escaped when its text cannot be encoded", "\\udc" in a_buf.getvalue() or "\\ud800" in a_buf.getvalue(), repr(a_buf.getvalue()))
    # F8: a count read that sees the state change between the state and archive reads reports the reason only
    d = tempfile.mkdtemp()
    rc, _ = main_run(["--tickers", "POUL", "--out", d, "--pause", "0"], fake([[item(1, "01-Mar-2023 09:00")]]))
    good = H.count_row(d, "POUL")
    check("981l F8: control: an undisturbed read returns real counts", good.get("rows_since_2022") == 1, str(good))
    o_load = H.load_existing
    def disturbing(path, rejected=None, require=False):
        r = o_load(path, rejected, require)
        sp = os.path.join(d, "_state", "POUL.json")
        st = json.load(open(sp))
        st["finished_at"] = "2099-01-01T00:00:00+00:00"       # a second publication lands mid-read
        open(sp, "w").write(json.dumps(st))
        return r
    H.load_existing = disturbing
    try:
        row = H.count_row(d, "POUL")
    finally:
        H.load_existing = o_load
    check("981l F8: a publication landing during the read gives a reason-only row (no counts)",
          "rows_since_2022" not in row and "changed during read" in row.get("stop_reason", ""), str(row))
    check("981l F8: the read_lock docstring no longer claims no writer can hold a lock that does not exist",
          "no writer\n    can have created" not in (H.read_lock.__doc__ or "") and "UNLOCKED" in (H.read_lock.__doc__ or ""))
    # F9: provenance does not depend on the completion state
    d = tempfile.mkdtemp()
    base_a = "https://a.example/api"
    H.store(d, "AAA", {"1": H.to_row(item(1, "01-Mar-2023 09:00"))}, dict(meta, cid=1), since, base_a)
    os.remove(os.path.join(d, "_state", "AAA.json"))              # the 981b window: archive present, state gone
    try:
        H.store(d, "AAA", {"2": H.to_row(item(2, "02-Mar-2023 09:00"))}, dict(meta, cid=2), since, "https://b.example/api")
        merged = True
    except H.SourceMismatch:
        merged = False
    check("981l F9: a run against another source never merges rows after the state is gone", not merged)
    ids = sorted(json.loads(l)["id"] for l in open(os.path.join(d, "AAA.jsonl")))
    check("981l F9: the archive still holds only the first source's rows", ids == ["1"], str(ids))
    o2, _ = H.store(d, "AAA", {"3": H.to_row(item(3, "03-Mar-2023 09:00"))}, dict(meta, cid=1), since, base_a)
    check("981l F9: the same source still merges after the state is gone", sorted(r["id"] for r in o2) == ["1", "3"], str([r["id"] for r in o2]))
    d = tempfile.mkdtemp()
    H.store(d, "AAA", {"1": H.to_row(item(1, "01-Mar-2023 09:00"))}, dict(meta, cid=1), since, base_a)
    os.remove(os.path.join(d, "_state", "AAA.json"))
    os.remove(os.path.join(d, "_state", "AAA.source.json"))
    try:
        H.store(d, "AAA", {}, dict(meta, cid=1), since, base_a)
        unk = False
    except H.SourceMismatch as e:
        unk = "unknown" in str(e)
    check("981l F9: an archive with no readable state or source record is not merged (source unknown)", unk)
    d = tempfile.mkdtemp()
    o3, _ = H.store(d, "AAA", {"1": H.to_row(item(1, "01-Mar-2023 09:00"))}, dict(meta, cid=1), since, base_a)
    check("981l F9: a first store with no archive needs no record", len(o3) == 1 and os.path.exists(os.path.join(d, "_state", "AAA.source.json")))
    # F10: the skip decision does not need the exclusive ticker lock
    d = tempfile.mkdtemp()
    main_run(["--tickers", "POUL", "--out", d, "--pause", "0"], fake([[item(1, "01-Mar-2023 09:00")]]))
    o_tl = H.ticker_lock
    def denied(*a, **k):
        raise PermissionError(13, "read-only _state")
    H.ticker_lock = denied
    calls = []
    try:
        rc, out = main_run(["--tickers", "POUL", "--out", d, "--pause", "0"], fake([[item(1, "01-Mar-2023 09:00")]], calls=calls))
    finally:
        H.ticker_lock = o_tl
    check("981l F10: a stored ticker is skipped (exit 0, no request) when the exclusive lock is not available",
          rc == 0 and calls == [] and "skipped" in out, str((rc, calls, out[-200:])))


def test_981m_findings():
    since = dt.datetime(2022, 1, 1)
    meta = {"symbol": "AAA", "cid": 1, "pages_read": 1, "total_elements": 1,
            "order_ok": True, "stopped": "isLast", "undated": 0}
    row = lambda i: {str(i): H.to_row(item(i, "01-Mar-2023 09:00"))}
    ids = lambda dd: sorted(json.loads(l)["id"] for l in open(os.path.join(dd, "AAA.jsonl"), encoding="utf-8"))
    # 981-1: a legacy archive (no record names a base) is unproven and refused
    d = tempfile.mkdtemp()
    H.store(d, "AAA", row(1), meta, since, H.BASE)
    for n in ("AAA.json", "AAA.source.json"):
        pth = os.path.join(d, "_state", n)
        rec = json.load(open(pth)); rec.pop("base"); json.dump(rec, open(pth, "w"))
    before = open(os.path.join(d, "AAA.jsonl"), "rb").read()
    try:
        H.store(d, "AAA", row(2), meta, since, "https://other.example/api")
        refused = False
    except H.SourceMismatch:
        refused = True
    check("981m 981-1: a legacy state and source record with no base are refused, archive unchanged",
          refused and open(os.path.join(d, "AAA.jsonl"), "rb").read() == before)
    try:
        H.store(d, "AAA", row(2), meta, since, H.BASE)
        refused2 = False
    except H.SourceMismatch:
        refused2 = True
    check("981m 981-1: even the default source cannot be shown to match a legacy archive", refused2)
    d2 = tempfile.mkdtemp()
    H.store(d2, "AAA", row(1), meta, since, H.BASE)
    pth = os.path.join(d2, "_state", "AAA.json")
    rec = json.load(open(pth)); rec.pop("base"); json.dump(rec, open(pth, "w"))
    H.store(d2, "AAA", row(2), meta, since, H.BASE)
    check("981m 981-1: a source record that carries the base proves a base-less state (same source merges)", ids(d2) == ["1", "2"])
    try:
        H.store(d2, "AAA", row(3), meta, since, "https://other.example/api")
        other = False
    except H.SourceMismatch:
        other = True
    check("981m 981-1: records that carry a base still refuse another base", other)
    # 981-2: the source record is written before the archive; a failed archive write keeps it
    d3 = tempfile.mkdtemp()
    H.store(d3, "AAA", row(1), meta, since, H.BASE)
    order, o_wa = [], H.write_atomic
    def wa(path, text, *a, **k):
        order.append(os.path.basename(str(path)))
        if str(path).endswith("AAA.jsonl"):
            raise OSError("disk full")
        return o_wa(path, text, *a, **k)
    H.write_atomic = wa
    try:
        try:
            H.store(d3, "AAA", row(2), meta, since, H.BASE)
            failed = False
        except OSError:
            failed = True
    finally:
        H.write_atomic = o_wa
    check("981m 981-2: the source record is written before the archive", order[:2] == ["AAA.source.json", "AAA.jsonl"], str(order))
    check("981m 981-2: after a failed archive write the source record remains", failed and json.load(
        open(os.path.join(d3, "_state", "AAA.source.json"))).get("base") == H.BASE)
    H.store(d3, "AAA", row(2), meta, since, H.BASE)
    check("981m 981-2: a same-source retry proceeds", ids(d3) == ["1", "2"])
    # 981-3: the skip is rechecked after the archive check
    d4 = tempfile.mkdtemp()
    H.store(d4, "AAA", row(1), meta, since, H.BASE)
    sp = os.path.join(d4, "_state", "AAA.json")
    ns = type("A", (), {})(); ns.since, ns.base, ns.out = "2022-01-01", H.BASE, d4
    check("981m 981-3: control, a stable matching state is skipped", H._skip_decision(ns, "AAA", sp) is True)
    o_ex, flipped = os.path.isfile, []   # 981ab ab-5: the archive check is isfile now
    def ex(pth):
        r = o_ex(pth)
        if str(pth).endswith("AAA.jsonl") and not flipped:
            flipped.append(1)   # a run publishes a different cutoff between the two reads
            rec = json.load(open(sp)); rec["since"] = "2019-01-01"; json.dump(rec, open(sp, "w"))
        return r
    os.path.isfile = ex
    try:
        res = H._skip_decision(ns, "AAA", sp)
    finally:
        os.path.isfile = o_ex
    check("981m 981-3: a state that changes after the archive check is not skipped", res is False and flipped, str(res))


def test_981n_findings():
    import contextlib
    import io
    import re
    import shutil
    root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
    readme = open(os.path.join(root, "docs", "disclosure_harvest", "README.md"), encoding="utf-8").read()
    # N1: the documented retry schedule is the real one (two waits), checked against the code
    sl = []
    o_open = H._OPENER
    def boom(req, timeout=None):
        raise OSError("down")
    H._OPENER = Opener(boom)
    try:
        try:
            H.http_get("https://x/y", sleep=sl.append, pause=0, retries=3)
        except OSError:
            pass
    finally:
        H._OPENER = o_open
    check("981n N1: three failed attempts wait twice, max(2,pause) then max(4,pause)", sl == [2, 4], str(sl))
    check("981n N1: the README no longer claims an 8 s wait or a pages-only pause",
          "2/4/8" not in readme and "0.5 s sleep between pages" not in readme
          and "no 8 s wait exists" in readme and "lookup, every page request and each ticker transition" in readme)
    # N2: the documented POUL command uses a fresh --out; the committed legacy archive refuses in place
    check("981n N2: the documented POUL command does not point at the committed archive",
          _poul_block_ok(readme), "")
    pages = [[item(5, "10-Mar-2023 09:00")]]
    committed = os.path.join(root, "docs", "disclosure_harvest", "ann2")
    scratch = os.path.join(tempfile.mkdtemp(), "ann2")
    shutil.copytree(committed, scratch)
    o_get = H.http_get
    H.http_get = fake(pages)
    try:
        with contextlib.redirect_stdout(io.StringIO()) as b1:
            rc_old = H.main(["--tickers", "POUL", "--out", scratch, "--pause", "0", "--force"])
        fresh = os.path.join(tempfile.mkdtemp(), "poul-proof")
        with contextlib.redirect_stdout(io.StringIO()):
            rc_new = H.main(["--tickers", "POUL", "--out", fresh, "--pause", "0", "--force"])
    finally:
        H.http_get = o_get
    check("981n N2: in place on a copy of the committed archive the run exits 3 with the source refusal",
          rc_old == 3 and "legacy records with no source" in b1.getvalue(), b1.getvalue()[-300:])
    check("981n N2: against a fresh --out the same command exits 0", rc_new == 0)
    # N3: a base-less marker with no archive does not block a fresh harvest; with an archive it still refuses
    since = dt.datetime(2022, 1, 1)
    meta = {"symbol": "AAA", "cid": 1, "pages_read": 1, "total_elements": 1,
            "order_ok": True, "stopped": "isLast", "undated": 0}
    row = lambda i: {str(i): H.to_row(item(i, "01-Mar-2023 09:00"))}
    d = tempfile.mkdtemp()
    H.store(d, "AAA", row(1), meta, since, H.BASE)
    for n in ("AAA.json", "AAA.source.json"):
        pth = os.path.join(d, "_state", n)
        rec = json.load(open(pth)); rec.pop("base"); json.dump(rec, open(pth, "w"))
    os.remove(os.path.join(d, "AAA.jsonl"))
    try:
        H.store(d, "AAA", row(2), meta, since, H.BASE)
        ok = True
    except H.SourceMismatch:
        ok = False
    ids = sorted(json.loads(l)["id"] for l in open(os.path.join(d, "AAA.jsonl"), encoding="utf-8")) if ok else None
    src = json.load(open(os.path.join(d, "_state", "AAA.source.json")))
    check("981n N3: legacy markers with no archive let a fresh harvest store, with a proven source record",
          ok and ids == ["2"] and src.get("base") == H.BASE, str((ok, ids, src)))
    d2 = tempfile.mkdtemp()
    H.store(d2, "AAA", row(1), meta, since, H.BASE)
    for n in ("AAA.json", "AAA.source.json"):
        pth = os.path.join(d2, "_state", n)
        rec = json.load(open(pth)); rec.pop("base"); json.dump(rec, open(pth, "w"))
    try:
        H.store(d2, "AAA", row(2), meta, since, H.BASE)
        refused = False
    except H.SourceMismatch:
        refused = True
    check("981n N3: legacy markers WITH an archive still refuse", refused)


def test_981o_null_base():
    import json
    import shutil
    import tempfile
    d = tempfile.mkdtemp(prefix="981o-")
    try:
        meta = {"cid": "62", "symbol": "POUL", "stopped": "isLast"}
        since = dt.datetime(2022, 1, 1)
        H.store(d, "POUL", {"1": H.to_row(item(1, "15-Jun-2023 09:00"))}, meta, since)
        src = json.load(open(os.path.join(d, "_state", "POUL.source.json")))
        st = json.load(open(os.path.join(d, "_state", "POUL.json")))
        check("981o: a base-less store() records the default source, not null",
              src.get("base") == H.BASE and st.get("base") == H.BASE, str((src, st)))
        err = None
        try:
            H.store(d, "POUL", {"2": H.to_row(item(2, "16-Jun-2023 09:00"))}, meta, since,
                    base="https://other.example/api")
        except H.SourceMismatch as e:
            err = e
        check("981o: a later write for another base, same cid, is refused", err is not None, str(err))
        ids = sorted(json.loads(l)["id"] for l in open(os.path.join(d, "POUL.jsonl"), encoding="utf-8"))
        check("981o: the refused write merged nothing", ids == ["1"], str(ids))
        # a stored null from an earlier version is compared as the default source
        for f in ("POUL.source.json", "POUL.json"):
            p = os.path.join(d, "_state", f)
            j = json.load(open(p))
            j["base"] = None
            open(p, "w").write(json.dumps(j))
        err = None
        try:
            H.store(d, "POUL", {"3": H.to_row(item(3, "17-Jun-2023 09:00"))}, meta, since,
                    base="https://other.example/api")
        except H.SourceMismatch as e:
            err = e
        check("981o: a stored null base is compared as the default source", err is not None, str(err))
        H.store(d, "POUL", {"4": H.to_row(item(4, "18-Jun-2023 09:00"))}, meta, since)
        ids = sorted(json.loads(l)["id"] for l in open(os.path.join(d, "POUL.jsonl"), encoding="utf-8"))
        check("981o: the default source still merges onto a stored null", ids == ["1", "4"], str(ids))
        # legacy: no base key at all keeps the 981m refusal
        for f in ("POUL.source.json", "POUL.json"):
            p = os.path.join(d, "_state", f)
            j = json.load(open(p))
            j.pop("base", None)
            open(p, "w").write(json.dumps(j))
        err = None
        try:
            H.store(d, "POUL", {"5": H.to_row(item(5, "19-Jun-2023 09:00"))}, meta, since)
        except H.SourceMismatch as e:
            err = e
        check("981o: records with no base key at all are still refused", err is not None, str(err))
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_981p_findings():
    import contextlib
    import io
    import shutil
    import types
    since = dt.datetime(2022, 1, 1)
    meta = {"cid": "62", "symbol": "POUL", "stopped": "isLast"}
    # 2: a correction that moved before --since replaces and removes the archived copy
    d = tempfile.mkdtemp()
    H.store(d, "POUL", {"5": H.to_row(item(5, "10-Jun-2023 09:00")), "6": H.to_row(item(6, "11-Jun-2023 09:00"))}, meta, since)
    rows, m = run([[item(5, "31-Dec-2021 09:00"), item(6, "12-Jun-2023 09:00")]])
    H.store(d, "POUL", rows, meta, since)
    kept = {json.loads(l)["id"]: json.loads(l) for l in open(os.path.join(d, "POUL.jsonl"), encoding="utf-8")}
    check("981p-2: the stale archived copy of a row corrected to before --since is removed",
          sorted(kept) == ["6"] and kept["6"]["date"] == "12-Jun-2023 09:00", str(kept))
    # 3: no archive, a leftover source record for another source: a rerun proceeds
    d = tempfile.mkdtemp()
    os.makedirs(os.path.join(d, "_state"))
    json.dump({"cid": "999", "base": "https://other.example/api", "symbol": "POUL"},
              open(os.path.join(d, "_state", "POUL.source.json"), "w"))
    err = None
    try:
        H.store(d, "POUL", {"1": H.to_row(item(1, "10-Jun-2023 09:00"))}, meta, since)
    except H.SourceMismatch as e:
        err = e
    check("981p-3: a source record with no archive does not refuse a rerun", err is None, str(err))
    d = tempfile.mkdtemp()
    H.store(d, "POUL", {"1": H.to_row(item(1, "10-Jun-2023 09:00"))}, meta, since)
    err = None
    try:
        H.store(d, "POUL", {"2": H.to_row(item(2, "10-Jun-2023 09:00"))}, {"cid": "1", "symbol": "POUL"}, since)
    except H.SourceMismatch as e:
        err = e
    check("981p-3: with an archive present another cid is still refused", err is not None)
    # 4 and 8: skip, retry hint and recheck use the normalised base and current stop reasons
    d = tempfile.mkdtemp()
    os.makedirs(os.path.join(d, "_state"))
    open(os.path.join(d, "POUL.jsonl"), "w").write('{"id": "1", "date": "05-Mar-2023 09:00"}\n')
    sp = os.path.join(d, "_state", "POUL.json")
    a = types.SimpleNamespace(since="2022-01-01", base=H.BASE, out=d)

    def decide(st):
        json.dump(st, open(sp, "w"))
        with contextlib.redirect_stdout(io.StringIO()):
            return H._skip_decision(a, "POUL", sp), H._old_marker(d, "POUL", "2022-01-01", H.BASE)
    check("981p-4: a stored null base skips and hints as the default source",
          decide({"since": "2022-01-01", "base": None, "stopped": "isLast"}) == (True, True))
    check("981p-4: a missing base key still does not match",
          decide({"since": "2022-01-01", "stopped": "isLast"}) == (False, False))
    check("981p-4: another base does not match",
          decide({"since": "2022-01-01", "base": "https://other.example/api", "stopped": "isLast"}) == (False, False))
    check("981p-8: an old-rule marker (reached before --since) is not skipped and gives no skip hint",
          decide({"since": "2022-01-01", "base": H.BASE, "stopped": "reached before --since"}) == (False, False))
    check("981p-8: an isLast marker is skipped", decide({"since": "2022-01-01", "base": H.BASE, "stopped": "isLast"}) == (True, True))
    check("981p-8: an empty-page marker is skipped", decide({"since": "2022-01-01", "base": H.BASE, "stopped": "empty page"}) == (True, True))
    check("981p-8: max_pages is not skipped", decide({"since": "2022-01-01", "base": H.BASE, "stopped": "max_pages"}) == (False, False))
    # 5: --pause is validated at parse time
    # 981q q-5: a sentinel getter is installed BEFORE the loop: a regression of
    # the parse-time check must fail the test, never make a live lookup.
    _o_get5 = H.http_get
    def _sentinel(*a_, **k_):
        raise AssertionError("981q q-5: http_get called while --pause was invalid")
    H.http_get = _sentinel
    for bad in ("inf", "-inf", "nan", "1e300", "9223372037"):
        err = io.StringIO()
        try:
            with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                H.main(["--tickers", "POUL", "--out", tempfile.mkdtemp(), "--pause", bad])
            rc = None
        except SystemExit as e:
            rc = e.code
        check("981p-5: --pause %s is rejected at parse time" % bad, rc == 2 and "--pause" in err.getvalue(), "%r %s" % (rc, err.getvalue()))
    H.http_get = _o_get5
    o_get = H.http_get
    H.http_get = lambda u, **k: {"data": {"companies": {"items": []}}}
    try:
        for good in ("0", "0.5"):
            try:
                with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
                    H.main(["--tickers", "POUL", "--out", tempfile.mkdtemp(), "--pause", good])
                ok = True
            except SystemExit as e:
                ok = False
            check("981p-5: --pause %s stays valid" % good, ok)
    finally:
        H.http_get = o_get
    # 6: a stored cutoff that differs from this run's gives a reason-only row
    d = tempfile.mkdtemp()
    H.store(d, "POUL", {"1": H.to_row(item(1, "10-Jun-2023 09:00"))}, meta, dt.datetime(2023, 1, 1))
    r = H.count_row(d, "POUL", None, "2022-01-01")
    check("981p-6: a different stored since gives a reason-only row, no counts",
          r.get("api_total") is None and r.get("rows_since_2022") is None and "since" in r["stop_reason"], str(r))
    r = H.count_row(d, "POUL", None, "2023-01-01")
    check("981p-6: the matching cutoff reports counts", r.get("rows_since_2022") == 1, str(r))
    tbl = os.path.join(d, "t.tsv")
    with contextlib.redirect_stdout(io.StringIO()):
        H.write_table(d, ["POUL"], tbl, None, "2022-01-01")
    check("981p-6: write_table passes the run's cutoff", "differs" in open(tbl).read())
    # 7: a test's temporary directories are removed, also when it fails
    made = []

    def boom():
        made.append(tempfile.mkdtemp())
        os.makedirs(os.path.join(made[0], "x"))
        raise RuntimeError("fails")
    try:
        _guard(boom)
    except RuntimeError:
        pass
    check("981p-7: a failing test's temporary directory is removed", made and not os.path.exists(made[0]), str(made))


def test_981q_findings():
    import contextlib, io
    d = tempfile.mkdtemp(); _MADE.append(d)
    meta = {"cid": 7, "total_elements": 1, "pages_read": 1, "order_ok": True, "undated": 0, "stopped": "isLast"}
    since = dt.datetime(2022, 1, 1)
    row = lambda i, dd: H.to_row({"id": i, "title": "t", "date": dd})
    # q-2: an older fetch cannot replace a newer committed result
    newer = {"2": row("2", "10-Jun-2023 09:00")}
    older = {"1": row("1", "10-Jun-2023 09:00")}
    H.store(d, "POUL", newer, meta, since, None, 2000)
    try:
        H.store(d, "POUL", older, meta, since, None, 1000); sup = False
    except H.Superseded:
        sup = True
    ids = sorted(H.load_existing(os.path.join(d, "POUL.jsonl")))
    check("981q q-2: an older fetch is refused and the newer archive is unchanged", sup and ids == ["2"], str((sup, ids)))
    H.store(d, "POUL", {"3": row("3", "11-Jun-2023 09:00")}, meta, since, None, 3000)
    check("981q q-2: a later fetch still publishes", sorted(H.load_existing(os.path.join(d, "POUL.jsonl"))) == ["2", "3"])
    os.remove(os.path.join(d, "_state", "POUL.json"))
    try:
        H.store(d, "POUL", older, meta, since, None, 1000); sup2 = False
    except H.Superseded:
        sup2 = True
    check("981q q-2: the order survives a removed completion state (provenance record)", sup2)
    H.store(d, "POUL", {"4": row("4", "12-Jun-2023 09:00")}, meta, since, None)
    check("981q q-2: no fetch time keeps the unordered behaviour", "4" in H.load_existing(os.path.join(d, "POUL.jsonl")))
    # q-3: an escaped unpaired surrogate in saved state gives a reason-only row
    d2 = tempfile.mkdtemp(); _MADE.append(d2)
    H.store(d2, "POUL", {"1": row("1", "10-Jun-2023 09:00")}, meta, since)
    sp = os.path.join(d2, "_state", "POUL.json")
    st = json.load(open(sp)); st["total_elements"] = "\ud800x"
    open(sp, "w").write(json.dumps(st))
    r = H.count_row(d2, "POUL", None, "2022-01-01")
    check("981q q-3: invalid metadata gives a reason-only row", r.get("api_total") is None and "invalid" in r["stop_reason"], str(r))
    tbl = os.path.join(d2, "t.tsv")
    with contextlib.redirect_stdout(io.StringIO()):
        H.write_table(d2, ["POUL"], tbl, None, "2022-01-01")
    check("981q q-3: the table write does not raise", os.path.exists(tbl))
    st["total_elements"] = "caf\u00e9"; open(sp, "w", encoding="utf-8").write(json.dumps(st, ensure_ascii=False))
    r = H.count_row(d2, "POUL", None, "2022-01-01")
    check("981q q-3: valid Unicode is preserved", r.get("api_total") == "caf\u00e9", str(r))
    # q-4: --table path collisions are refused before any harvest
    out = tempfile.mkdtemp(); _MADE.append(out)
    calls = []
    o_get = H.http_get
    H.http_get = lambda *a_, **k_: calls.append(1) or {"data": {"companies": {"items": []}}}
    try:
        for label, rel in (("archive", "POUL.jsonl"), ("state", "_state/POUL.json"),
                           ("provenance", "_state/POUL.source.json"), ("lock", "_state/POUL.lock")):
            err = io.StringIO()
            try:
                with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                    H.main(["--tickers", "POUL", "--out", out, "--pause", "0", "--table", os.path.join(out, rel)])
                rc = None
            except SystemExit as e:
                rc = e.code
            check("981q q-4: --table onto the ticker %s is refused before harvesting" % label, rc == 2 and not calls, str((rc, calls)))
        check("981q q-4: any file inside _state is refused, also another ticker's",
              H.table_path_conflict(out, ["POUL"], os.path.join(out, "_state", "OTHER.json")) is not None)
        check("981q q-4: any .jsonl directly in --out is refused",
              H.table_path_conflict(out, ["POUL"], os.path.join(out, "OTHER.jsonl")) is not None)
        link = os.path.join(out, "lnk.tsv")
        if _try_symlink(os.path.join(out, "POUL.jsonl"), link, "981q q-4 symlink to the archive"):
            check("981q q-4: a symlink to the archive is refused", H.table_path_conflict(out, ["POUL"], link) is not None)
        check("981q q-4: a separate report path is valid",
              H.table_path_conflict(out, ["POUL"], os.path.join(out, "count.tsv")) is None
              and H.table_path_conflict(out, ["POUL"], os.path.join(tempfile.gettempdir(), "x.tsv")) is None)
    finally:
        H.http_get = o_get


def test_981r_findings():
    import contextlib, io
    meta = {"cid": 7, "total_elements": 1, "pages_read": 1, "order_ok": True, "undated": 0, "stopped": "isLast"}
    since = dt.datetime(2022, 1, 1)
    # r-2: a whitespace-only date is absent; the selected text is kept as is
    r = H.to_row({"id": 1, "date": "   ", "dateTime": "10-Jun-2023 09:00"})
    check("981r r-2: whitespace-only date falls back to dateTime", r["date"] == "10-Jun-2023 09:00", str(r))
    r = H.to_row({"id": 1, "date": " 10-Jun-2023 09:00 ", "dateTime": "x"})
    check("981r r-2: a usable date is kept with its original text", r["date"] == " 10-Jun-2023 09:00 ", str(r))
    r = H.to_row({"id": 1, "date": " ", "dateTime": "\t"})
    check("981r r-2: both whitespace-only gives an empty date", r["date"] == "", str(r))
    r = H.to_row({"id": 1, "date": "", "dateTime": "10-Jun-2023 09:00"})
    check("981r r-2: an empty date still falls back", r["date"] == "10-Jun-2023 09:00")
    # r-3: a failed source write leaves the marker and the archive
    d = tempfile.mkdtemp(); _MADE.append(d)
    row = H.to_row({"id": 1, "headline": "h", "date": "10-Jun-2023 09:00"})
    H.store(d, "POUL", {"1": row}, meta, since)
    os.remove(os.path.join(d, "_state", "POUL.source.json"))   # provenance only in the marker
    o_wa = H.write_atomic
    def failing(path, text):
        if path.endswith(".source.json"):
            raise OSError("disk full")
        return o_wa(path, text)
    H.write_atomic = failing
    try:
        try:
            H.store(d, "POUL", {"2": H.to_row({"id": 2, "headline": "h", "date": "11-Jun-2023 09:00"})}, meta, since); raised = False
        except OSError:
            raised = True
    finally:
        H.write_atomic = o_wa
    check("981r r-3: the failing source write raised", raised)
    check("981r r-3: the completion marker survives it", os.path.exists(os.path.join(d, "_state", "POUL.json")))
    try:
        H.store(d, "POUL", {"2": H.to_row({"id": 2, "headline": "h", "date": "11-Jun-2023 09:00"})}, meta, since); again = True
    except H.SourceMismatch:
        again = False
    check("981r r-3: a retry is not refused with SourceMismatch", again)
    # r-4: the ticker list is deduplicated in order
    out = tempfile.mkdtemp(); _MADE.append(out)
    seen = []
    o_get = H.http_get
    def get(u, **k):
        seen.append(u)
        return {"data": {"companies": {"items": []}}}
    H.http_get = get
    o_ht = H.harvest_ticker
    syms_run = []
    def ht(sym, *a_, **k_):
        syms_run.append(sym)
        return [], {"cid": None}
    H.harvest_ticker = ht
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            H.main(["--tickers", "poul, FAIT,POUL,FAITA,fait", "--out", out, "--pause", "0"])
    finally:
        H.http_get = o_get; H.harvest_ticker = o_ht
    check("981r r-4: duplicates removed, order kept, FAIT and FAITA distinct", syms_run == ["POUL", "FAIT", "FAITA"], str(syms_run))


def test_981v_findings():
    import contextlib, io, unittest.mock as um
    meta = {"cid": 7, "total_elements": 1, "pages_read": 1, "order_ok": True, "undated": 0, "stopped": "isLast"}
    since = dt.datetime(2022, 1, 1)
    row = lambda i: H.to_row({"id": i, "title": "t", "date": "10-Jun-2023 09:00"})
    # v-2: ASCII digits only in the year
    check("981v v-2: an underscore year is not a date", H.parse_date("10-Jun-2_23 09:00") is None)
    check("981v v-2: a non-ASCII-digit year is not a date", H.parse_date("10-Jun-\u0662\u0660\u0662\u0663 09:00") is None)
    check("981v v-2: a normal four-digit year stays valid", H.parse_date("10-Jun-2023 09:00") == dt.datetime(2023, 6, 10, 9, 0))
    # v-3: the counter file is never empty during an update
    d = tempfile.mkdtemp()
    check("981v v-3: first generation is 1", H.next_generation(d) == 1)
    with um.patch.object(H.os, "write", side_effect=OSError("disk full")):
        try:
            H.next_generation(d)
            failed = False
        except OSError:
            failed = True
    cp = os.path.join(d, "_state", "_generation")
    check("981v v-3: a failed write raises and leaves the previous generation readable", failed and open(cp).read().strip() == "1", repr(open(cp).read()))
    check("981v v-3: the next call continues at 2, not a restart at 1", H.next_generation(d) == 2)
    # 981w w-1: a stop partway through the update never leaves a decreased counter. A partial
    # write of "100" over "99" used to leave "19"; now the swap is atomic.
    d = tempfile.mkdtemp()
    os.makedirs(os.path.join(d, "_state"))
    cp = os.path.join(d, "_state", "_generation")
    open(cp, "w").write("99")
    real_write = os.write
    def short_write_then_die(fd, data):
        real_write(fd, data[:1])
        raise OSError("stopped after one byte")
    with um.patch.object(H.os, "write", short_write_then_die):
        try:
            H.next_generation(d); died = False
        except OSError:
            died = True
    check("981w w-1: a partial write leaves the counter at the complete old value 99 and consumes no generation",
          died and open(cp).read().strip() == "99", repr(open(cp).read()))
    check("981w w-1: the next call takes 100", H.next_generation(d) == 100)
    d = tempfile.mkdtemp()
    seen = []
    real_replace = os.replace
    with um.patch.object(H.os, "replace", lambda a, b: (seen.append((os.path.basename(a), os.path.basename(b))), real_replace(a, b))[1]):
        H.next_generation(d)
    check("981w w-1: a temp file is replaced over the counter (981ac ac-1: unique exclusive name)",
          len(seen) == 1 and seen[0][1] == "_generation" and re.fullmatch(r"_generation\.[0-9a-f]{12}\.tmp", seen[0][0]) is not None, str(seen))
    # v-4: the Superseded success path needs the same base, company id and cutoff
    def run(d, base_kw, meta_cid=7, gen=5, extra=()):
        m = dict(meta, cid=meta_cid)
        with um.patch.object(H, "harvest_ticker", lambda *a, **k: ({"1": row("1")}, dict(m))), \
                um.patch.object(H, "next_generation", lambda out: gen):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = H.main(["--tickers", "POUL", "--out", d, "--pause", "0", "--force", "--since", "2022-01-01"]
                            + list(base_kw) + list(extra))
        return rc, buf.getvalue()
    for label, stored_base, run_cid, want_rc in (
            ("another base", "https://other.example/api", 7, 3),
            ("another company id", H.BASE, 8, 3),
            ("the same base, cid and cutoff", H.BASE, 7, 0)):
        d = tempfile.mkdtemp()
        H.store(d, "POUL", {"9": row("9")}, meta, since, stored_base, 100)   # newer committed result
        before = open(os.path.join(d, "POUL.jsonl"), "rb").read()
        tbl = os.path.join(d, "t.tsv")
        rc, out = run(d, [], meta_cid=run_cid, extra=["--table", tbl])
        check("981v v-4: a newer committed result with %s: exit %d" % (label, want_rc), rc == want_rc, "%s %s" % (rc, out))
        check("981v v-4: the newer archive is unchanged (%s)" % label, open(os.path.join(d, "POUL.jsonl"), "rb").read() == before)
        if want_rc == 3:
            check("981v v-4: the older run is listed INCOMPLETE (%s)" % label, "INCOMPLETE tickers (1): POUL" in out, out)
    # v-5: ticker-list JSON structure
    for label, doc in (("a numeric ticker", {"rows": [{"ticker": 42}]}), ("a non-object row", {"rows": ["x"]}),
                       ("rows not a list", {"rows": "x"}), ("a non-object document", [1])):
        d = tempfile.mkdtemp()
        tj = os.path.join(d, "t.json")
        json.dump(doc, open(tj, "w"))
        code = None
        try:
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                H.main(["--tickers-json", tj, "--out", os.path.join(d, "o"), "--pause", "0"])
        except SystemExit as e:
            code = e.code
        except Exception as e:   # a traceback is the defect
            code = "traceback %s" % type(e).__name__
        check("981v v-5: %s is a parser error (exit 2), not a traceback" % label, code == 2, str(code))
    d = tempfile.mkdtemp()
    tj = os.path.join(d, "t.json")
    json.dump({"rows": [{"ticker": "abc.ca"}]}, open(tj, "w"))
    seen = []
    with um.patch.object(H, "harvest_ticker", lambda sym, *a, **k: seen.append(sym) or ({}, {"cid": None, "stopped": None})):
        with contextlib.redirect_stdout(io.StringIO()):
            H.main(["--tickers-json", tj, "--out", os.path.join(d, "o"), "--pause", "0"])
    check("981v v-5: a valid ticker keeps its .CA handling", seen == ["ABC"], str(seen))


def test_981u_import_leaves_tempfile():
    import subprocess
    code = ("import sys, tempfile; orig = tempfile.mkdtemp; sys.path.insert(0, %r); "
            "import test_harvest_mubasher_announcements as T; "
            "print(tempfile.mkdtemp is orig)" % os.path.dirname(os.path.abspath(__file__)))
    p = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    check("981u u-1: importing the module leaves tempfile.mkdtemp untouched", p.stdout.strip() == "True", p.stdout + p.stderr)


def test_981s_findings():
    import contextlib, io, unittest.mock as um
    meta = {"cid": 7, "total_elements": 1, "pages_read": 1, "order_ok": True, "undated": 0, "stopped": "isLast"}
    since = dt.datetime(2022, 1, 1)
    row = lambda i: H.to_row({"id": i, "title": "t", "date": "10-Jun-2023 09:00"})

    def run_main(d, extra, gen, fetch_rows=None):
        rows = fetch_rows if fetch_rows is not None else {"1": row("1")}
        m = dict(meta)
        with um.patch.object(H, "harvest_ticker", lambda *a, **k: (dict(rows), dict(m))), \
             um.patch.object(H, "next_generation", lambda out: gen):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = H.main(["--tickers", "POUL", "--out", d, "--pause", "0", "--force"] + extra)
        return rc, buf.getvalue()

    # s-2: a source record alone (written before the archive is replaced) is
    # provenance, not a committed publication: the older run is incomplete.
    d = tempfile.mkdtemp()
    os.makedirs(os.path.join(d, "_state"))
    with open(os.path.join(d, "_state", "POUL.source.json"), "w") as f:
        json.dump({"cid": 7, "base": H.BASE, "symbol": "POUL", "fetch_started": 9000}, f)
    rc, out = run_main(d, [], 100)
    check("981s s-2: a newer source record without a committed state gives exit 3", rc == 3 and "INCOMPLETE tickers (1): POUL" in out, str((rc, out)))
    check("981s s-2: nothing was published by the older run", not os.path.exists(os.path.join(d, "POUL.jsonl")))
    # a committed newer result for the SAME --since stays a silent skip (exit 0)
    d = tempfile.mkdtemp()
    H.store(d, "POUL", {"2": row("2")}, meta, since, None, 9000)
    rc, out = run_main(d, [], 100)
    check("981s s-2: a committed newer result for the same --since keeps exit 0", rc == 0, str((rc, out)))
    # s-5: committed newer result for ANOTHER --since: incomplete
    d = tempfile.mkdtemp()
    H.store(d, "POUL", {"2": row("2")}, meta, dt.datetime(2023, 1, 1), None, 9000)
    rc, out = run_main(d, [], 100)
    check("981s s-5: a newer committed result for another --since gives exit 3", rc == 3 and "POUL" in out.split("INCOMPLETE tickers")[-1], str((rc, out)))

    # s-4: the order number does not depend on the wall clock
    d = tempfile.mkdtemp()
    with um.patch.object(H.time, "time_ns", side_effect=[5000, 4000, 3000, 2000]):
        g = [H.next_generation(d) for _ in range(3)]
    check("981s s-4: generations increase even when the clock goes backwards", g == [1, 2, 3], str(g))
    d = tempfile.mkdtemp()
    with um.patch.object(H, "harvest_ticker", lambda *a, **k: ({"1": row("1")}, dict(meta))):
        with contextlib.redirect_stdout(io.StringIO()):
            H.main(["--tickers", "POUL", "--out", d, "--pause", "0", "--force"])
    st = json.load(open(os.path.join(d, "_state", "POUL.json")))
    check("981s s-4: main stores the generation, not a nanosecond clock reading", st["fetch_started"] == 1, str(st))

    # s-3: an unpaired surrogate in the stored since gives a reason-only row, table write works
    d = tempfile.mkdtemp()
    H.store(d, "POUL", {"1": row("1")}, meta, since, None, 1)
    sp = os.path.join(d, "_state", "POUL.json")
    st = json.load(open(sp)); st["since"] = "20\ud800"
    open(sp, "w").write(json.dumps(st))
    r = H.count_row(d, "POUL", None, "2022-01-01")
    check("981s s-3: bad stored since gives a reason-only row", "differs" in r["stop_reason"] and "cid" not in r, str(r))
    tbl = os.path.join(d, "t.tsv")
    with contextlib.redirect_stdout(io.StringIO()):
        H.write_table(d, ["POUL"], tbl, None, "2022-01-01")
    check("981s s-3: the table write does not raise", os.path.exists(tbl))
    st["since"] = "2023-01-01"; open(sp, "w").write(json.dumps(st))
    r = H.count_row(d, "POUL", None, "2022-01-01")
    check("981s s-3: a valid cutoff mismatch keeps its readable reason", "stored since 2023-01-01 differs" in r["stop_reason"], str(r))

    # s-6: fresh --out, --table inside it, no ticker creates the directory
    d = os.path.join(tempfile.mkdtemp(), "fresh")
    tbl = os.path.join(d, "reports", "t.tsv")
    with um.patch.object(H, "harvest_ticker", lambda *a, **k: ({}, {"cid": None, "stopped": None})):
        with contextlib.redirect_stdout(io.StringIO()):
            rc = H.main(["--tickers", "POUL", "--out", d, "--table", tbl, "--pause", "0"])
    check("981s s-6: the table is written when no ticker created the out dir", rc == 0 and os.path.exists(tbl), str(rc))
    # the collision guard is kept
    # 981v v-7: a sentinel getter keeps this test offline if the guard regresses (a
    # request would raise, not reach the network), and the parser exit code is asserted.
    class _Offline(AssertionError):
        pass

    def _sentinel(*a, **k):
        raise _Offline("the collision test made an HTTP request")
    code = None
    try:
        with um.patch.object(H, "http_get", _sentinel), contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            H.main(["--tickers", "POUL", "--out", d, "--table", os.path.join(d, "POUL.jsonl")])
    except SystemExit as e:
        code = e.code
    except _Offline:
        code = "request"
    check("981s s-6: the q-4 collision guard still refuses", code == 2 and not os.path.exists(os.path.join(d, "POUL.jsonl")), str(code))

    # s-8 / 981z z-6: behavioural check. Run the q-3 Unicode round trip in a child process whose
    # default encoding is ASCII: a fixture written without an explicit encoding fails there.
    import subprocess
    code = ("import sys; sys.path.insert(0, %r)\n"
            "import builtins; _o = builtins.open\n"
            "def _op(f, mode='r', buffering=-1, encoding=None, *a, **k):\n"
            "    return _o(f, mode, buffering, 'ascii' if (encoding is None and 'b' not in mode) else encoding, *a, **k)\n"
            "builtins.open = _op\n"
            "import tempfile, os; _t = os.path.join(tempfile.mkdtemp(), 'x')\n"
            "try:\n"
            "    open(_t, 'w').write('\\u00e9'); raise SystemExit('ascii default not established')\n"
            "except UnicodeEncodeError:\n"
            "    pass\n"
            "import test_harvest_mubasher_announcements as T; "
            "T._guard(T.test_981q_findings); print('FAILED=%%d' %% T.FAILED)" % os.path.dirname(os.path.abspath(__file__)))
    env = dict(os.environ, PYTHONUTF8="0", PYTHONCOERCECLOCALE="0", LC_ALL="C", LANG="C", PYTHONIOENCODING="utf-8")
    pr = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env)
    check("981z z-6: the Unicode fixture round-trips under an ASCII default encoding",
          pr.returncode == 0 and "FAILED=0" in pr.stdout, (pr.stdout + pr.stderr)[-400:])


def test_981t_findings():
    import contextlib, io, unittest.mock as um
    meta = {"cid": 7, "total_elements": 1, "pages_read": 1, "order_ok": True, "undated": 0, "stopped": "isLast"}
    since = dt.datetime(2022, 1, 1)
    row = lambda i: H.to_row({"id": i, "title": "t", "date": "10-Jun-2023 09:00"})
    # t-1: the year has exactly four digits
    check("981t t-1: a three-digit year is undated", H.parse_date("10-Jun-202 09:00") is None)
    check("981t t-1: a zero-padded five-digit year is undated", H.parse_date("10-Jun-02023 09:00") is None)
    check("981t t-1: a four-digit year stays valid", H.parse_date("10-Jun-2023 09:00") == dt.datetime(2023, 6, 10, 9, 0))
    # t-2: a symlinked _state directory is protected at its real location
    base = tempfile.mkdtemp()
    out = os.path.join(base, "out"); real = os.path.join(base, "real_state")
    os.makedirs(out); os.makedirs(real)
    if _try_symlink(real, os.path.join(out, "_state"), "981t t-2 symlinked _state"):
        r = H.table_path_conflict(out, ["POUL"], os.path.join(real, "report.tsv"))
        check("981t t-2: a report inside the real directory behind a symlinked _state is refused", r is not None, str(r))
    check("981t t-2: a separate report path stays valid", H.table_path_conflict(out, ["POUL"], os.path.join(base, "rep.tsv")) is None)
    # t-3: a skipped ticker republished for another cutoff after the skip decision
    d = tempfile.mkdtemp()
    H.store(d, "POUL", {"1": row("1")}, meta, since, None, 1)
    real_lock = H.read_lock
    @contextlib.contextmanager
    def lock_then_republish(out_dir, sym):
        with real_lock(out_dir, sym):
            yield
        # the shared lock is released: another run republishes for another cutoff
        H.store(d, sym, {"2": row("2")}, meta, dt.datetime(2023, 1, 1), None, 2)
    with um.patch.object(H, "read_lock", lock_then_republish):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = H.main(["--tickers", "POUL", "--out", d, "--pause", "0"])
    check("981t t-3: a skip republished with another cutoff gives exit 3",
          rc == 3 and "INCOMPLETE tickers (1): POUL" in buf.getvalue(), str((rc, buf.getvalue())))
    d = tempfile.mkdtemp()
    H.store(d, "POUL", {"1": row("1")}, meta, since, None, 1)
    # 981ag ag-6: offline sentinel getter, and the skip itself is asserted (not only exit 0)
    net = []
    def sentinel(url, **kw):
        net.append(url)
        raise OSError("network reached in an offline control")
    o_get6 = H.http_get
    H.http_get = sentinel
    try:
        with contextlib.redirect_stdout(io.StringIO()) as buf6:
            rc = H.main(["--tickers", "POUL", "--out", d, "--pause", "0"])
    finally:
        H.http_get = o_get6
    check("981t t-3: an untouched skip stays complete (exit 0), reports the skip and never reaches the network",
          rc == 0 and not net and "POUL: skipped (state exists for this --since)" in buf6.getvalue(), str((rc, net, buf6.getvalue())))


def test_981x_findings():
    import contextlib
    import io
    import threading
    import unittest.mock as um
    row = lambda i: H.to_row(item(int(i), "05-Mar-2023 09:00"))
    meta = {"symbol": "POUL", "cid": 7, "pages_read": 1, "total_elements": 1,
            "order_ok": True, "stopped": "isLast", "undated": 0}
    since = dt.datetime(2022, 1, 1)

    def run_main(d, extra=(), tickers="POUL", gen=None, ht=None):
        ht = ht or (lambda sym, *a, **k: ({"1": row("1")}, dict(meta, symbol=sym)))
        patches = [um.patch.object(H, "harvest_ticker", ht)]
        if gen is not None:
            patches.append(um.patch.object(H, "next_generation", lambda out: gen))
        with contextlib.ExitStack() as st:
            for pt in patches:
                st.enter_context(pt)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = H.main(["--tickers", tickers, "--out", d, "--pause", "0", "--force",
                             "--since", "2022-01-01"] + list(extra))
        return rc, buf.getvalue()

    # x-1: a matching Superseded completes the ticker only with its archive present
    d = tempfile.mkdtemp()
    H.store(d, "POUL", {"9": row("9")}, meta, since, H.BASE, 100)
    rc, out = run_main(d, gen=5)
    check("981x x-1: matching committed state WITH archive: exit 0, not published", rc == 0 and "not published" in out, out)
    os.remove(os.path.join(d, "POUL.jsonl"))
    rc, out = run_main(d, gen=5, extra=["--table", os.path.join(d, "t.tsv")])
    check("981x x-1: matching committed state, archive missing: INCOMPLETE, exit 3",
          rc == 3 and "INCOMPLETE tickers (1): POUL" in out, "%s %s" % (rc, out))
    check("981x x-1: the archive is not recreated by the older run", not os.path.exists(os.path.join(d, "POUL.jsonl")))

    # x-2: a symlinked protected file is protected at its resolved location too
    d = tempfile.mkdtemp()
    elsewhere = tempfile.mkdtemp()
    out_dir = os.path.join(d, "out")
    os.makedirs(os.path.join(out_dir, "_state"))
    real = os.path.join(elsewhere, "real.jsonl")
    open(real, "w").write("")
    link = os.path.join(out_dir, "POUL.jsonl")
    if _try_symlink(real, link, "981x x-2 symlinked archive"):
        check("981x x-2: the report path that is the symlink's target collides",
              H.table_path_conflict(out_dir, ["POUL"], real) is not None)
        check("981x x-2: the symlink path itself collides", H.table_path_conflict(out_dir, ["POUL"], link) is not None)
    check("981x x-2: an unrelated report path stays valid",
          H.table_path_conflict(out_dir, ["POUL"], os.path.join(elsewhere, "report.tsv")) is None)
    sl = os.path.join(out_dir, "_state", "POUL.json")
    real_state = os.path.join(elsewhere, "state.json")
    if _try_symlink(real_state, sl, "981x x-2 symlinked state file"):
        check("981x x-2: a symlinked state file is protected at its target",
              H.table_path_conflict(out_dir, ["POUL"], real_state) is not None)

    # x-3: a lone-surrogate ticker from --tickers-json is a parser error; valid Unicode passes
    d = tempfile.mkdtemp()
    tj = os.path.join(d, "t.json")
    with open(tj, "w", encoding="utf-8") as f:
        f.write('{"rows": [{"ticker": "\\ud800"}]}')
    code = None
    try:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            H.main(["--tickers-json", tj, "--out", os.path.join(d, "o"), "--pause", "0"])
    except SystemExit as e:
        code = e.code
    check("981x x-3: a lone-surrogate ticker exits through the parser error (2)", code == 2, str(code))
    with open(tj, "w", encoding="utf-8") as f:
        json.dump({"rows": [{"ticker": "\u00e9a"}]}, f)
    code = None
    try:
        with um.patch.object(H, "harvest_ticker", lambda *a, **k: ({}, {"cid": None, "stopped": "isLast", "pages_read": 0})):
            with contextlib.redirect_stdout(io.StringIO()):
                code = H.main(["--tickers-json", tj, "--out", os.path.join(d, "o2"), "--pause", "0", "--force"])
    except SystemExit as e:
        code = "exit %s" % e.code
    check("981x x-3: a valid Unicode ticker is kept and the run proceeds", code == 0, str(code))

    # x-4: one ticker's reservation and fetch are one step under its lock (the later
    # fetch is the later generation); other tickers do not wait
    # 981ac ac-6: the scenario runs in a forked child with a timeout, so a lock regression
    # (a nested store() that deadlocks while worker A holds the ticker lock) is REPORTED
    # instead of hanging the suite. The offline mocks stay installed inside the child until
    # its workers finish (the untimed joins are inside the child); the parent stops the child.
    def x4_scenario(d):   # 981ad ad-5: the PARENT allocates and registers d, so it is cleaned even when the child dies
        log = []
        a_in_fetch, release_a = threading.Event(), threading.Event()
        counter = [0]
        def gen(out):
            counter[0] += 1
            log.append(("res", threading.current_thread().name, counter[0]))
            return counter[0]
        def ht(sym, *a, **k):
            nm = threading.current_thread().name
            log.append(("fetch", nm, sym))
            if nm == "A" and sym == "POUL":
                a_in_fetch.set()
                release_a.wait(5)
            return ({nm: row(1 if nm == "A" else 2)}, dict(meta, symbol=sym))
        results = {}
        def work(nm, tick):
            results[nm] = H.main(["--tickers", tick, "--out", d, "--pause", "0", "--force", "--since", "2022-01-01"])
        # 981y y-7: the patches are installed ONCE in the parent thread and held through every join,
        # so no worker's enter/exit can restore the real function while another worker still runs.
        with contextlib.redirect_stdout(io.StringIO()), \
                um.patch.object(H, "harvest_ticker", ht), um.patch.object(H, "next_generation", gen):
            started = []
            try:
                ta = threading.Thread(target=work, args=("A", "POUL"), name="A")
                ta.start(); started.append(ta)
                a_in_fetch.wait(5)
                # 981z z-5: while A is inside its fetch, the exclusive ticker lock cannot be taken on a separate descriptor
                import fcntl as _fc
                _fd = os.open(os.path.join(d, "_state", "POUL.lock"), os.O_RDWR | os.O_CREAT, 0o644)
                try:
                    _fc.flock(_fd, _fc.LOCK_EX | _fc.LOCK_NB)
                    lock_free_during_fetch = True
                    _fc.flock(_fd, _fc.LOCK_UN)
                except BlockingIOError:
                    lock_free_during_fetch = False
                finally:
                    os.close(_fd)
                tb = threading.Thread(target=work, args=("B", "POUL"), name="B")
                tb.start(); started.append(tb)
                tb.join(0.4)
                b_reserved_early = any(e[0] == "res" and e[1] == "B" for e in log)
                tc = threading.Thread(target=work, args=("C", "OTHR"), name="C")
                tc.start(); started.append(tc)
                tc.join(2)
                c_done = not tc.is_alive()
                release_a.set()
            finally:
                # 981ab ab-9: every worker stops (untimed joins) before the offline patches are released
                release_a.set()
                for _t in started:
                    _t.join()
        return log, results, lock_free_during_fetch, b_reserved_early, c_done
    import multiprocessing as _mp
    # 981ae ae-8: the flock scenario needs fork and flock; the no-flock scenario (981ad ad-1) runs everywhere
    if H.fcntl is not None and "fork" in _mp.get_all_start_methods():
        _ctx = _mp.get_context("fork")
        _q = _ctx.Queue()
        d = tempfile.mkdtemp(); _MADE.append(d)
        _proc = _ctx.Process(target=lambda: _q.put(x4_scenario(d)))
        _proc.start()
        _res = None
        try:
            _res = _q.get(timeout=60)
        except Exception:
            _res = None
        _proc.join(5)
        if _proc.is_alive():
            _proc.terminate()
            _proc.join(5)
        check("981ac ac-6: the x-4 lock scenario finished inside its 60 s bound (a deadlock would report here)", _res is not None)
        if _res is not None:   # 981ad ad-6: a missing child result is recorded above; no archive assertions on an empty directory
            log, results, lock_free_during_fetch, b_reserved_early, c_done = _res
            check("981x x-4: B does not reserve while A's fetch of the same ticker runs", not b_reserved_early, str(log))
            check("981x x-4: a different ticker is not blocked by A's fetch", c_done, str(log))
            check("981z z-5: the exclusive ticker lock is held during the fetch", not lock_free_during_fetch)
            seq = [(e[0], e[1]) for e in log if e[1] in ("A", "B") and (e[0] == "res" or e[2] == "POUL")]
            check("981x x-4: for one ticker reservation then fetch, A entirely before B",
                  seq == [("res", "A"), ("fetch", "A"), ("res", "B"), ("fetch", "B")], str(log))
            check("981x x-4: both runs exit 0 and B's row is the published archive",
                  results.get("A") == 0 and results.get("B") == 0
                  and [json.loads(l)["id"] for l in open(os.path.join(d, "POUL.jsonl"), encoding="utf-8")] == ["2", "1"]
                  and json.load(open(os.path.join(d, "_state", "POUL.json")))["fetch_started"] == [e[2] for e in log if e[0] == "res" and e[1] == "B"][0],
                  "%s %s %s" % (results, open(os.path.join(d, "POUL.jsonl"), encoding="utf-8").read()[:200], json.load(open(os.path.join(d, "_state", "POUL.json"))).get("fetch_started")))
            check("981x x-4: B's generation is greater than A's",
                  [e[2] for e in log if e[0] == "res" and e[1] == "A"][0] < [e[2] for e in log if e[0] == "res" and e[1] == "B"][0], str(log))
    else:
        _say_skip = "981ae ae-8: flock/fork scenario skipped on this platform"

    # x-5: the cutoff mismatch seen by the report read makes a STORED ticker incomplete
    d = tempfile.mkdtemp()
    o_store = H.store
    def store_then_republish(out, sym, *a, **k):
        r = o_store(out, sym, *a, **k)
        sp = os.path.join(out, "_state", sym + ".json")
        st = json.load(open(sp))
        st["since"] = "2021-01-01"
        json.dump(st, open(sp, "w"))
        return r
    tbl = os.path.join(d, "t.tsv")
    with um.patch.object(H, "store", store_then_republish):
        rc, out = run_main(d, extra=["--table", tbl])
    check("981x x-5: a stored ticker whose archive is for another cutoff at report time: INCOMPLETE, exit 3",
          rc == 3 and "INCOMPLETE tickers (1): POUL" in out, "%s %s" % (rc, out))
    d = tempfile.mkdtemp()
    tbl = os.path.join(d, "t.tsv")
    rc, out = run_main(d, extra=["--table", tbl])
    lines = open(tbl, encoding="utf-8").read().splitlines()
    check("981x x-5: an unchanged publication keeps its counts and exits 0",
          rc == 0 and "INCOMPLETE" not in out and lines[1].split("\t")[0] == "POUL" and lines[1].split("\t")[4] == "1", "%s %s" % (rc, lines))

    # 981ap-2: a legacy state with no ordering value
    def legacy(d):
        for nm in ("POUL.json", "POUL.source.json"):
            pth = os.path.join(d, "_state", nm)
            st = json.load(open(pth))
            st.pop("fetch_started", None)
            json.dump(st, open(pth, "w"))
    d = tempfile.mkdtemp()
    H.store(d, "POUL", {"1": H.to_row(item(1, "15-Jun-2022 09:00")), "2": H.to_row(item(2, "01-Mar-2023 09:00"))},
            meta, since, H.BASE, 10)
    legacy(d)
    before = open(os.path.join(d, "POUL.jsonl"), "rb").read()
    try:
        H.store(d, "POUL", {"3": row(3)}, meta, dt.datetime(2023, 1, 1), H.BASE, 5)
        refused = False
    except H.Superseded as e:
        refused = e.committed_since == "2022-01-01"
    check("981ap-2: a stale run with a LATER --since over a legacy archive is refused", refused)
    check("981ap-2: the archived rows are untouched", open(os.path.join(d, "POUL.jsonl"), "rb").read() == before)
    o, _ = H.store(d, "POUL", {"3": row(3)}, meta, since, H.BASE, 5)
    check("981ap-2: an ordinary refresh (same --since) is still published and merged",
          sorted(r["id"] for r in o) == ["1", "2", "3"], str([r["id"] for r in o]))
    legacy(d)
    o, _ = H.store(d, "POUL", {"4": row(4)}, meta, dt.datetime(2021, 1, 1), H.BASE, 5)
    check("981ap-2: an EARLIER --since over a legacy archive is allowed", "4" in [r["id"] for r in o])
    # the integer check is unchanged
    H.store(d, "POUL", {"5": row(5)}, meta, since, H.BASE, 50)
    try:
        H.store(d, "POUL", {"6": row(6)}, meta, since, H.BASE, 40)
        sup = False
    except H.Superseded:
        sup = True
    check("981ap-2: an integer fetch_started still orders publications", sup)

    # 981y y-2: a failed same-cutoff refresh of a legacy archive must not lose the cutoff record
    d = tempfile.mkdtemp()
    H.store(d, "POUL", {"1": H.to_row(item(1, "15-Jun-2022 09:00")), "2": H.to_row(item(2, "01-Mar-2023 09:00"))},
            meta, since, H.BASE, 10)
    legacy(d)
    arch = os.path.join(d, "POUL.jsonl")
    before = open(arch, "rb").read()
    o_wa = H.write_atomic
    def failing(pth, body, *a_, **k_):
        if pth == arch:
            raise OSError("disk full")
        return o_wa(pth, body, *a_, **k_)
    H.write_atomic = failing
    try:
        try:
            H.store(d, "POUL", {"3": row(3)}, meta, since, H.BASE, 20)
        except OSError:
            pass
    finally:
        H.write_atomic = o_wa
    check("981y y-2: the failed refresh left no state marker (precondition)", not os.path.exists(os.path.join(d, "_state", "POUL.json")))
    try:
        H.store(d, "POUL", {"4": row(4)}, meta, dt.datetime(2023, 1, 1), H.BASE, 30)
        refused = False
    except H.Superseded as e:
        refused = e.committed_since == "2022-01-01"
    check("981y y-2: after the failed refresh a LATER --since is still refused (legacy cutoff kept in the source record)", refused)
    check("981y y-2: the pre-2023 row is still archived", open(arch, "rb").read() == before and b'"1"' in before)
    o, _ = H.store(d, "POUL", {"5": row(5)}, meta, since, H.BASE, 40)
    check("981y y-2: a successful same-cutoff refresh publishes and keeps the pre-2023 row",
          "1" in [r["id"] for r in o] and "5" in [r["id"] for r in o])
    o, _ = H.store(d, "POUL", {"6": row(6)}, meta, dt.datetime(2023, 1, 1), H.BASE, 50)
    check("981y y-2: after that ordered publication a later narrowing is allowed (state and source carry the ordering)",
          "6" in [r["id"] for r in o] and "1" not in [r["id"] for r in o], str([r["id"] for r in o]))


def test_981y_findings():
    import contextlib, io, tempfile as _tf
    import urllib.error as _ue
    # y-1: a permanent 4xx fails on the first attempt without backoff; 5xx and network errors retry
    def attempts(exc_factory):
        calls, sleeps = [], []
        o_op = H._OPENER
        def fn(*a, **k):
            calls.append(1)
            raise exc_factory()
        H._OPENER = Opener(fn)
        try:
            try:
                H.http_get("https://english.mubasher.info/x", sleep=sleeps.append)
                kind = "returned"
            except H.Fatal:
                kind = "Fatal"
            except OSError:
                kind = "OSError"
        finally:
            H._OPENER = o_op
        return kind, len(calls), len(sleeps)
    herr = lambda c: (lambda: _ue.HTTPError("https://x", c, "m", None, None))
    for code in (401, 403, 404):   # 981z z-1: only these stop the run
        check("981y y-1: HTTP %d raises Fatal on the first attempt, no retry, no sleep" % code,
              attempts(herr(code)) == ("Fatal", 1, 0), str(attempts(herr(code))))
    for code in (400, 410, 429):   # 981z z-1: other permanent 4xx fail the ticker (OSError), no retry
        check("981z z-1: HTTP %d is an OSError on the first attempt, no retry, no sleep" % code,
              attempts(herr(code)) == ("OSError", 1, 0), str(attempts(herr(code))))
    check("981y y-1: HTTP 503 still retries (3 attempts, 2 sleeps) and ends as OSError", attempts(herr(503)) == ("OSError", 3, 2), str(attempts(herr(503))))
    check("981y y-1: a network error still retries", attempts(lambda: _ue.URLError("down")) == ("OSError", 3, 2))
    # y-5: a publication that lands between the unlocked skip check and the ticker lock is skipped
    with _tf.TemporaryDirectory() as d5:
        os.makedirs(os.path.join(d5, "_state"))
        o_get, o_rl = H.http_get, H.read_lock
        calls = []

        @contextlib.contextmanager
        def racing_read_lock(out_dir, sym):
            yield   # the unlocked check ran (state absent -> not skipped); now another run publishes
            json.dump({"cid": 1, "total_elements": 1, "pages_read": 1, "order_ok": True, "undated": 0,
                       "stopped": "isLast", "since": "2022-01-01", "base": None, "fetch_started": 1},
                      open(os.path.join(out_dir, "_state", sym + ".json"), "w"))
            open(os.path.join(out_dir, sym + ".jsonl"), "w").write('{"id": "1", "date": "01-Mar-2023 09:00"}\n')
        H.read_lock = racing_read_lock
        H.http_get = lambda u, **k: calls.append(u) or (_ for _ in ()).throw(OSError("network down"))
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                rc = H.main(["--tickers", "AAA", "--out", d5, "--pause", "0", "--since", "2022-01-01"])
        finally:
            H.http_get, H.read_lock = o_get, o_rl
        check("981y y-5: a publication made while waiting for the lock is skipped: no fetch, exit 0, not incomplete",
              rc == 0 and not calls and "skipped (state exists" in buf.getvalue(), "%s %s %s" % (rc, calls, buf.getvalue()[-200:]))
    # y-4: a ticker this run stored whose report read finds no valid publication is INCOMPLETE (exit 3)
    import unittest.mock as _um
    ymeta = {"symbol": "AAA", "cid": 1, "pages_read": 1, "total_elements": 1, "order_ok": True,
             "stopped": "isLast", "undated": 0}
    def y4(label, damage):
        d4 = _tf.mkdtemp()
        tbl = os.path.join(d4, "rep", "t.tsv")
        o_store = H.store
        def store2(out, sym, *a_, **k_):
            res = o_store(out, sym, *a_, **k_)
            damage(out, sym)
            return res
        buf = io.StringIO()
        with _um.patch.object(H, "harvest_ticker", lambda sym, *a_, **k_: ({"1": H.to_row(item(1, "01-Mar-2023 09:00"))}, dict(ymeta, symbol=sym))), \
                _um.patch.object(H, "store", store2), contextlib.redirect_stdout(buf):
            rc = H.main(["--tickers", "AAA", "--out", d4, "--pause", "0", "--since", "2022-01-01", "--table", tbl])
        check("981y y-4: %s -> exit 3 with INCOMPLETE listing AAA" % label,
              rc == 3 and "INCOMPLETE tickers (1): AAA" in buf.getvalue(), "%s %s" % (rc, buf.getvalue()[-300:]))
    y4("state file missing at report time", lambda o, s_: os.remove(os.path.join(o, "_state", s_ + ".json")))
    y4("archive missing at report time", lambda o, s_: os.remove(os.path.join(o, s_ + ".jsonl")))
    y4("state unreadable at report time", lambda o, s_: open(os.path.join(o, "_state", s_ + ".json"), "w").write("{"))
    o_le = H.load_existing
    def chg(path, *a_, **k_):
        r_ = o_le(path, *a_, **k_)
        sp_ = os.path.join(os.path.dirname(os.path.dirname(path)) if "_state" in path else os.path.dirname(path), "_state", "AAA.json")
        if os.path.exists(sp_) and not chg.done:
            chg.done = True
            st_ = json.load(open(sp_)); st_["finished_at"] = "x"; json.dump(st_, open(sp_, "w"))
        return r_
    chg.done = False
    with _um.patch.object(H, "load_existing", chg):
        y4("state changed during the report read", lambda o, s_: None)
    d4 = _tf.mkdtemp(); buf = io.StringIO()
    with _um.patch.object(H, "harvest_ticker", lambda sym, *a_, **k_: ({"1": H.to_row(item(1, "01-Mar-2023 09:00"))}, dict(ymeta, symbol=sym))), contextlib.redirect_stdout(buf):
        rc = H.main(["--tickers", "AAA", "--out", d4, "--pause", "0", "--since", "2022-01-01", "--table", os.path.join(d4, "t.tsv")])
    check("981y y-4: an intact publication with numeric rows stays successful (exit 0)", rc == 0, str(rc))
    # b-1: the committed full/ann2 records carry an integer ordering baseline (0, below the first
    # generation a run can reserve, which is 1), so a later --since is not refused as legacy
    import glob as _g
    ann2 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "docs", "disclosure_harvest", "full", "ann2", "_state")
    recs = sorted(_g.glob(os.path.join(ann2, "*.json")))
    if recs:
        bad = [os.path.basename(r_) for r_ in recs
               if not (isinstance(json.load(open(r_)).get("fetch_started"), int)
                       and not isinstance(json.load(open(r_)).get("fetch_started"), bool))]
        check("981y b-1: all %d committed ann2 state and source records carry an integer fetch_started" % len(recs), not bad, str(bad[:5]))
        d6 = _tf.mkdtemp()
        import shutil as _sh
        os.makedirs(os.path.join(d6, "_state"))
        for nm in ("ARCC.json", "ARCC.source.json"):
            _sh.copy(os.path.join(ann2, nm), os.path.join(d6, "_state", nm))
        _sh.copy(os.path.join(ann2, "..", "ARCC.jsonl"), os.path.join(d6, "ARCC.jsonl")) if os.path.exists(os.path.join(ann2, "..", "ARCC.jsonl")) else None
        if os.path.exists(os.path.join(d6, "ARCC.jsonl")):
            cm = json.load(open(os.path.join(ann2, "ARCC.json")))
            o, _ = H.store(d6, "ARCC", {}, dict(cm), dt.datetime(2023, 1, 1), cm["base"], 1)
            check("981y b-1: a later --since over the migrated ARCC record is published, not refused as legacy", True)
    # y-3: a report path below a reserved harvest file is refused; ordinary report directories stay valid
    with _tf.TemporaryDirectory() as out:
        for rel in ("POUL.jsonl/report.tsv", "_state/POUL.json/report.tsv", "_state/POUL.lock/a/b.tsv",
                    "_state/POUL.source.json/r.tsv"):
            check("981y y-3: %s is refused" % rel, H.table_path_conflict(out, ["POUL"], os.path.join(out, rel)) is not None)
        for rel in ("reports/report.tsv", "OTHER/report.tsv", "POULX.jsonl.d/report.tsv"):
            check("981y y-3: %s stays valid" % rel, H.table_path_conflict(out, ["POUL"], os.path.join(out, rel)) is None)
        o_get = H.http_get
        H.http_get = lambda u, **k: (_ for _ in ()).throw(AssertionError("network reached"))
        try:
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                try:
                    rc = H.main(["--tickers", "POUL", "--out", out, "--pause", "0", "--table", os.path.join(out, "POUL.jsonl", "report.tsv")])
                except SystemExit as e:
                    rc = e.code
        finally:
            H.http_get = o_get
        check("981y y-3: main refuses that --table (exit 2) and creates no POUL.jsonl directory",
              rc == 2 and not os.path.exists(os.path.join(out, "POUL.jsonl")), str(rc))


def um_patch(*a, **k):
    import unittest.mock as _u
    return _u.patch.object(*a, **k)


def test_981z_findings():
    import contextlib, io, tempfile as _tf
    # z-2: a state marker without a string since does not count as a state marker; the source
    # record's legacy cutoff stays in force and a narrowing publication is refused
    meta = {"cid": 7, "total_elements": 1, "pages_read": 1, "order_ok": True, "undated": 0, "stopped": "isLast"}
    row = lambda i: H.to_row({"id": i, "title": "t", "date": "10-Jun-2023 09:00"})
    d = tempfile.mkdtemp(); _MADE.append(d)
    H.store(d, "POUL", {"1": row("1")}, meta, dt.datetime(2022, 1, 1), None, 5)
    sp = os.path.join(d, "_state", "POUL.json"); sf = os.path.join(d, "_state", "POUL.source.json")
    src = json.load(open(sf)); src["archive_since"] = "2022-01-01"; src["archive_legacy"] = True
    json.dump(src, open(sf, "w"))
    st = json.load(open(sp)); st.pop("since", None); st.pop("fetch_started", None); json.dump(st, open(sp, "w"))
    try:
        H.store(d, "POUL", {"2": row("2")}, meta, dt.datetime(2023, 1, 1), None, 6)
        refused = False
    except H.Superseded:
        refused = True
    check("981z z-2: a cutoff-less state marker falls through to the source record's legacy cutoff", refused)
    # z-3: the first component under --out ending in .jsonl is archive namespace
    with _tf.TemporaryDirectory() as out:
        for rel in ("ADIB.jsonl/report.tsv", "ADIB.jsonl/sub/r.tsv", "ADIB.jsonl"):
            check("981z z-3: %s is refused for a ticker not in the run" % rel,
                  H.table_path_conflict(out, ["POUL"], os.path.join(out, rel)) is not None)
        for rel in ("reports/ADIB.jsonl", "reports/report.tsv", "x.jsonl.d/r.tsv".replace("x.jsonl.d", "xjsonl")):
            check("981z z-3: %s stays valid" % rel, H.table_path_conflict(out, ["POUL"], os.path.join(out, rel)) is None)
    # z-1 end to end (981aa aa-11): the REAL H.http_get runs over a stubbed _OPENER. A 429 on BAD
    # fails only BAD (one request, no retry); POUL is looked up, paged to its terminal page and
    # published; the table carries POUL's numeric row and BAD's reason-only row; exit is 3.
    import urllib.error as _ue
    import urllib.parse as _up
    d2 = tempfile.mkdtemp(); _MADE.append(d2)
    reqs = []

    class _Resp:
        def __init__(self, obj):
            self._b = json.dumps(obj).encode("utf-8")
        def read(self):
            return self._b
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False

    def opener(req, timeout=30):
        u = req.full_url
        reqs.append(u)
        if "/search/global" in u:
            q = _up.parse_qs(_up.urlparse(u).query)["query"][0]
            if q == "BAD":
                raise _ue.HTTPError(u, 429, "Too Many Requests", {}, None)
            return _Resp({"data": {"companies": {"items": [{"id": 62, "symbol": "POUL", "market": "CASE"}]}}})
        return _Resp({"data": {"content": [{"id": "9", "headline": "h", "date": "10-Jun-2023 09:00",
                                             "description": "<div>d</div>"}],
                               "totalElements": 1, "isLast": True}})
    tbl = os.path.join(d2, "t.tsv")
    o_op = H._OPENER
    H._OPENER = Opener(opener)
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            rc = H.main(["--tickers", "BAD,POUL", "--out", d2, "--pause", "0", "--table", tbl, "--since", "2022-01-01"])
    finally:
        H._OPENER = o_op
    check("981aa aa-11: exit 3 (BAD incomplete), BAD requested once (429 not retried)",
          rc == 3 and sum(1 for u in reqs if "query=BAD" in u) == 1, "%s %s" % (rc, reqs))
    check("981aa aa-11: POUL was looked up and its announcements page fetched",
          any("query=POUL" in u for u in reqs) and any("/companyProfiles/62/announcements" in u for u in reqs), str(reqs))
    rows = [l.split("\t") for l in open(tbl, encoding="utf-8").read().splitlines()]
    hdr = rows[0]
    byt = {r[0]: dict(zip(hdr, r)) for r in rows[1:]}
    check("981aa aa-11: POUL row is numeric (cid 62, api_total 1, rows_since_2022 1, pages_read 1)",
          byt.get("POUL", {}).get("cid") == "62" and byt["POUL"]["api_total"] == "1"
          and byt["POUL"]["rows_since_2022"] == "1" and byt["POUL"]["pages_read"] == "1", str(byt.get("POUL")))
    check("981aa aa-11: BAD row has no counts", byt.get("BAD", {}).get("cid", "") == "" and "rows_since_2022" in hdr
          and byt["BAD"]["rows_since_2022"] == "", str(byt.get("BAD")))
    check("981aa aa-11: POUL archive and state are published",
          os.path.exists(os.path.join(d2, "POUL.jsonl")) and os.path.exists(os.path.join(d2, "_state", "POUL.json")))


def test_981ab_findings():
    import contextlib, io, tempfile as _tf
    row = lambda i: H.to_row({"id": i, "title": "t", "date": "10-Jun-2023 09:00"})
    meta = {"cid": 7, "total_elements": 1, "pages_read": 1, "order_ok": True, "undated": 0, "stopped": "isLast"}
    # ab-1: a max_pages marker must not lift the source record's legacy narrowing guard
    for stop, narrow_refused in (("max_pages", True), ("isLast", False)):
        d = tempfile.mkdtemp(); _MADE.append(d)
        H.store(d, "POUL", {"1": row("1")}, meta, dt.datetime(2022, 1, 1), None, 5)
        sp = os.path.join(d, "_state", "POUL.json"); sf = os.path.join(d, "_state", "POUL.source.json")
        src = json.load(open(sf)); src["archive_since"] = "2021-01-01"; src["archive_legacy"] = True
        json.dump(src, open(sf, "w"))
        st = json.load(open(sp)); st["stopped"] = stop; st["fetch_started"] = 3; json.dump(st, open(sp, "w"))
        try:
            H.store(d, "POUL", {"2": row("2")}, meta, dt.datetime(2022, 6, 1), None, 6)
            refused = False
        except H.Superseded:
            refused = True
        check("981ab ab-1: a %s marker %s the legacy narrowing guard" % (stop, "does not lift" if narrow_refused else "keeps its narrowing permission over"),
              refused == narrow_refused, str(refused))
    # ab-2: a marker with the right base but no cid cannot prove provenance
    d = tempfile.mkdtemp(); _MADE.append(d)
    H.store(d, "POUL", {"1": row("1")}, meta, dt.datetime(2022, 1, 1), None, 5)
    for fn in ("POUL.json", "POUL.source.json"):
        pth = os.path.join(d, "_state", fn)
        rec = json.load(open(pth)); rec.pop("cid", None); json.dump(rec, open(pth, "w"))
    try:
        H.store(d, "POUL", {"2": row("2")}, dict(meta, cid=8), dt.datetime(2022, 1, 1), None, 6)
        merged = True
    except H.SourceMismatch:
        merged = False
    check("981ab ab-2: a cid-less marker does not let a forced harvest of another company merge", not merged
          and list(H.load_existing(os.path.join(d, "POUL.jsonl"))) == ["1"])
    d = tempfile.mkdtemp(); _MADE.append(d)
    H.store(d, "POUL", {"1": row("1")}, dict(meta, cid=""), dt.datetime(2022, 1, 1), None, 5)
    try:
        H.store(d, "POUL", {"2": row("2")}, dict(meta, cid=""), dt.datetime(2022, 1, 1), None, 6)
        merged_empty = True
    except H.SourceMismatch:
        merged_empty = False
    check("981ab ab-2: an empty-string cid is not a usable company id either", not merged_empty)
    d = tempfile.mkdtemp(); _MADE.append(d)
    H.store(d, "POUL", {"1": row("1")}, meta, dt.datetime(2022, 1, 1), None, 5)
    H.store(d, "POUL", {"2": row("2")}, meta, dt.datetime(2022, 1, 1), None, 6)
    check("981ab ab-2 control: a record with the matching cid still merges",
          sorted(H.load_existing(os.path.join(d, "POUL.jsonl"))) == ["1", "2"])
    # ab-4: counts only from a terminal marker
    d = tempfile.mkdtemp(); _MADE.append(d)
    for stop in ("isLast", "empty page"):
        H.store(d, "POUL", {"1": row("1")}, dict(meta, stopped=stop), dt.datetime(2022, 1, 1), None, 5)
        r = H.count_row(d, "POUL", None, "2022-01-01")
        check("981ab ab-4: a %s marker still reports counts" % stop, r.get("rows_since_2022") == 1, str(r))
    sp = os.path.join(d, "_state", "POUL.json")
    st = json.load(open(sp)); st["stopped"] = "max_pages"; json.dump(st, open(sp, "w"))
    r = H.count_row(d, "POUL", None, "2022-01-01")
    check("981ab ab-4: a max_pages marker gives a reason-only row, no numbers",
          r.get("rows_since_2022") is None and r.get("api_total") is None and "not a completed run" in r["stop_reason"], str(r))
    unpub = {}
    with contextlib.redirect_stdout(io.StringIO()):
        H.write_table(d, ["POUL"], os.path.join(d, "t.tsv"), None, "2022-01-01", unpub)
    check("981ab ab-4: write_table marks that ticker incomplete (so the CLI exits 3)", "POUL" in unpub, str(unpub))
    # ab-5: a regular file only
    d = tempfile.mkdtemp(); _MADE.append(d)
    H.store(d, "POUL", {"1": row("1")}, meta, dt.datetime(2022, 1, 1), None, 5)
    arch = os.path.join(d, "POUL.jsonl"); sp = os.path.join(d, "_state", "POUL.json")
    ns = type("A", (), {})(); ns.since, ns.base, ns.out = "2022-01-01", H.BASE, d
    check("981ab ab-5 control: a regular archive skips", H._skip_decision(ns, "POUL", sp) is True)
    os.remove(arch); os.mkdir(arch)
    with contextlib.redirect_stdout(io.StringIO()):
        skip_dir = H._skip_decision(ns, "POUL", sp)
    r = H.count_row(d, "POUL", None, "2022-01-01")
    check("981ab ab-5: a directory POUL.jsonl does not satisfy the skip, the retry hint or the report",
          skip_dir is False and H._old_marker(d, "POUL", "2022-01-01") is False
          and r.get("rows_since_2022") is None and "archive missing" in r["stop_reason"], str((skip_dir, r)))
    os.rmdir(arch); open(arch, "w").close()
    _marker_published_empty(d, "POUL")
    with contextlib.redirect_stdout(io.StringIO()):
        skip_empty = H._skip_decision(ns, "POUL", sp)
    r = H.count_row(d, "POUL", None, "2022-01-01")
    check("981ab ab-5: a zero-byte regular file still qualifies", skip_empty is True and H._old_marker(d, "POUL", "2022-01-01") is True
          and r.get("rows_since_2022") == 0, str((skip_empty, r)))
    # ab-5 superseded-result path through main
    for kind in ("dir", "file"):
        d = tempfile.mkdtemp(); _MADE.append(d)
        os.makedirs(os.path.join(d, "_state"))
        if kind == "dir":
            os.mkdir(os.path.join(d, "POUL.jsonl"))
        else:
            open(os.path.join(d, "POUL.jsonl"), "w").close()
        def sup_store(*a, **k):
            raise H.Superseded("a newer fetch of POUL is already published", committed_since="2022-01-01",
                               committed_base=H.BASE, committed_cid=62, committed_stopped="isLast")
        o_get, o_st = H.http_get, H.store
        H.http_get, H.store = fake([[item(1, "10-Jun-2023 09:00")]]), sup_store
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                rc = H.main(["--tickers", "POUL", "--out", d, "--pause", "0", "--since", "2022-01-01"])
        finally:
            H.http_get, H.store = o_get, o_st
        check("981ab ab-5: superseded result with a %s archive is %s" % (kind, "INCOMPLETE (exit 3)" if kind == "dir" else "complete (exit 0)"),
              (rc == 3) if kind == "dir" else (rc == 0), buf.getvalue()[-300:])
    # ab-6: ticker diagnostics survive a strict-ASCII stdout
    d = tempfile.mkdtemp(); _MADE.append(d)
    o_get = H.http_get
    H.http_get = fake([[item(1, "10-Jun-2023 09:00")]], search_items=[])
    raw = io.BytesIO()
    ascii_out = io.TextIOWrapper(raw, encoding="ascii", errors="strict", write_through=True)
    err = None
    try:
        with contextlib.redirect_stdout(ascii_out):
            H.main(["--tickers", "\u00c9A", "--out", d, "--pause", "0", "--table", os.path.join(d, "t.tsv")])
    except UnicodeEncodeError as e:
        err = e
    finally:
        H.http_get = o_get
    ascii_out.flush()
    check("981ab ab-6: a Unicode ticker with no CASE match prints under strict ASCII without raising",
          err is None and b"\\xc9A" in raw.getvalue(), str((err, raw.getvalue()[:300])))
    check("981ab ab-6: the UTF-8 report keeps the ticker unchanged", "\u00c9A" in open(os.path.join(d, "t.tsv"), encoding="utf-8").read())
    # ab-3: archive and state entries of tickers outside the run are protected through symlinks
    with _tf.TemporaryDirectory() as base:
        out = os.path.join(base, "out"); os.makedirs(os.path.join(out, "_state"))
        elsewhere = os.path.join(base, "elsewhere"); os.makedirs(elsewhere)
        tgt_a = os.path.join(elsewhere, "adib_archive.jsonl"); open(tgt_a, "w").close()
        tgt_s = os.path.join(elsewhere, "adib_state.json"); open(tgt_s, "w").close()
        if _try_symlink(tgt_a, os.path.join(out, "ADIB.jsonl"), "981ab ab-3 symlinked archive"):
            check("981ab ab-3: a symlinked archive of another ticker is protected at its target",
                  H.table_path_conflict(out, ["POUL"], tgt_a) is not None)
        if _try_symlink(tgt_s, os.path.join(out, "_state", "ADIB.json"), "981ab ab-3 symlinked state file"):
            check("981ab ab-3: a symlinked state file of another ticker is protected at its target",
                  H.table_path_conflict(out, ["POUL"], tgt_s) is not None)
        check("981ab ab-3: an unrelated report path elsewhere stays valid",
              H.table_path_conflict(out, ["POUL"], os.path.join(elsewhere, "report.tsv")) is None)


def test_981aa_findings():
    import contextlib, io, tempfile as _tf
    meta = {"cid": 7, "total_elements": 1, "pages_read": 1, "order_ok": True, "undated": 0, "stopped": "isLast"}
    row = lambda i: H.to_row({"id": i, "title": "t", "date": "01-Mar-2022 09:00" if i == "1" else "10-Jun-2023 09:00"})
    # aa-2: an unparseable cutoff does not set state_ok; the source record's legacy cutoff stays in force
    for fs_present in (False, True):
        d = tempfile.mkdtemp(); _MADE.append(d)
        H.store(d, "POUL", {"1": row("1")}, meta, dt.datetime(2022, 1, 1), None, 5)
        sp = os.path.join(d, "_state", "POUL.json"); sf = os.path.join(d, "_state", "POUL.source.json")
        src = json.load(open(sf)); src["archive_since"] = "2022-01-01"; src["archive_legacy"] = True
        json.dump(src, open(sf, "w"))
        st = json.load(open(sp)); st["since"] = "invalid"
        if not fs_present:
            st.pop("fetch_started", None)
        else:
            st["fetch_started"] = 3          # older than this run (6): not superseding
        json.dump(st, open(sp, "w"))
        _arch_before = open(os.path.join(d, "POUL.jsonl"), "rb").read()
        try:
            H.store(d, "POUL", {"2": row("2")}, meta, dt.datetime(2023, 1, 1), None, 6)
            refused = False
        except H.Superseded:
            refused = True
        check("981aa aa-2: invalid-cutoff marker (fetch_started %s) falls through to the source record; narrowing refused"
              % fs_present, refused)
        check("981aa aa-2: the 2022 archive row is intact (archive bytes identical before and after the refused attempt)",
              open(os.path.join(d, "POUL.jsonl"), "rb").read() == _arch_before and "01-Mar-2022" in _arch_before.decode())
    # aa-2 control: a VALID ordered marker stays authoritative over an older legacy source record
    d = tempfile.mkdtemp(); _MADE.append(d)
    H.store(d, "POUL", {"1": row("1")}, meta, dt.datetime(2022, 1, 1), None, 5)
    sf = os.path.join(d, "_state", "POUL.source.json")
    src = json.load(open(sf)); src["archive_since"] = "2021-01-01"; src["archive_legacy"] = True
    json.dump(src, open(sf, "w"))
    try:
        H.store(d, "POUL", {"2": row("2")}, meta, dt.datetime(2022, 1, 1), None, 6)
        ok = True
    except H.Superseded:
        ok = False
    check("981aa aa-2: a valid ordered marker stays authoritative (same-cutoff refresh publishes)", ok)
    # aa-3: any descendant of the resolved _state is refused; reports/report.tsv stays valid
    with _tf.TemporaryDirectory() as out:
        for rel in ("_state/ADIB.json/report.tsv", "_state/sub/deep/r.tsv", "_state/x", "_state"):
            check("981aa aa-3: %s is refused" % rel,
                  H.table_path_conflict(out, ["POUL"], os.path.join(out, rel)) is not None)
        for rel in ("reports/report.tsv", "_statex/r.tsv", "report.tsv"):
            check("981aa aa-3: %s stays valid" % rel, H.table_path_conflict(out, ["POUL"], os.path.join(out, rel)) is None)
        link = os.path.join(out, "real_state"); os.makedirs(link)
        if _try_symlink(link, os.path.join(out, "_state"), "981aa aa-3 symlinked _state"):
            check("981aa aa-3: a descendant of a symlinked _state is refused at its real location",
                  H.table_path_conflict(out, ["POUL"], os.path.join(out, "_state", "ADIB.json", "r.tsv")) is not None)
    # aa-4: the console copy of the report survives a strict-ASCII stdout; the file keeps UTF-8
    d = tempfile.mkdtemp(); _MADE.append(d)
    tbl = os.path.join(d, "t.tsv")
    with um_patch(H, "count_row", lambda out, sym, failed=None, since=None, base=None: {"ticker": sym, "stop_reason": "caf\u00e9"}):
        raw = io.BytesIO()
        ascii_out = io.TextIOWrapper(raw, encoding="ascii", errors="strict", write_through=True)
        with contextlib.redirect_stdout(ascii_out):
            H.write_table(d, ["POUL"], tbl)
        ascii_out.flush()
    check("981aa aa-4: the report file keeps the UTF-8 text", "caf\u00e9" in open(tbl, encoding="utf-8").read())
    check("981aa aa-4: strict-ASCII console copy did not raise and carries the escaped text",
          b"caf\\xe9" in raw.getvalue(), raw.getvalue()[:200])
    # aa-1: _generation missing with a restored marker at fetch_started 20: the next number is above it
    d = tempfile.mkdtemp(); _MADE.append(d)
    H.store(d, "POUL", {"1": row("1")}, meta, dt.datetime(2022, 1, 1), None, 20)
    os.remove(os.path.join(d, "_state", "_generation")) if os.path.exists(os.path.join(d, "_state", "_generation")) else None
    g = H.next_generation(d)
    check("981aa aa-1: with the counter missing, the reservation exceeds a marker's fetch_started (21)", g == 21, str(g))
    check("981aa aa-1: the counter is persisted and increases again", H.next_generation(d) == 22)
    # a counter ahead of the markers is kept; a corrupt counter and a corrupt marker do not break it
    d = tempfile.mkdtemp(); _MADE.append(d)
    os.makedirs(os.path.join(d, "_state"))
    open(os.path.join(d, "_state", "_generation"), "w").write("50")
    json.dump({"fetch_started": 7}, open(os.path.join(d, "_state", "A.json"), "w"))
    open(os.path.join(d, "_state", "B.json"), "w").write("not json")
    json.dump({"fetch_started": True}, open(os.path.join(d, "_state", "C.json"), "w"))
    json.dump([20], open(os.path.join(d, "_state", "D.json"), "w"))
    check("981aa aa-1: counter 50 ahead of marker 7 gives 51; corrupt, boolean and non-object markers are ignored",
          H.next_generation(d) == 51)
    # aa-1: a boolean fetch_started is not an integer generation; a source record's counts too
    d = tempfile.mkdtemp(); _MADE.append(d)
    os.makedirs(os.path.join(d, "_state"))
    json.dump({"fetch_started": True}, open(os.path.join(d, "_state", "C.json"), "w"))
    check("981aa aa-1: counter missing and only a boolean marker: the first number is 1", H.next_generation(d) == 1)
    d = tempfile.mkdtemp(); _MADE.append(d)
    os.makedirs(os.path.join(d, "_state"))
    json.dump({"fetch_started": 30}, open(os.path.join(d, "_state", "POUL.source.json"), "w"))
    check("981aa aa-1: a .source.json record's fetch_started also sets the floor (31)", H.next_generation(d) == 31)
    # x-1 (981 residual): a Superseded run whose matching committed state has NO archive is INCOMPLETE;
    # with the archive present the same run is complete
    for have_archive in (True, False):
        dx = tempfile.mkdtemp(); _MADE.append(dx)
        H.store(dx, "POUL", {"1": row("1")}, dict(meta, cid=62), dt.datetime(2022, 1, 1), None, 1)

        def hv_x(sym, base, since, get, _dx=dx, _have=have_archive, **k):
            # another run reserves a LATER generation and publishes while this fetch is in flight
            H.store(_dx, "POUL", {"3": row("3")}, dict(meta, cid=62), dt.datetime(2022, 1, 1), None, 10 ** 6)
            if not _have:
                os.remove(os.path.join(_dx, "POUL.jsonl"))
            return {"2": row("2")}, dict(meta, cid=62)
        with um_patch(H, "harvest_ticker", hv_x), contextlib.redirect_stdout(io.StringIO()) as bx:
            rcx = H.main(["--tickers", "POUL", "--out", dx, "--pause", "0", "--force", "--since", "2022-01-01"])
        out_x = bx.getvalue()
        if have_archive:
            check("981aa x-1: matching newer state with its archive present: complete (exit 0), older fetch not published",
                  rcx == 0 and "this older fetch is not published" in out_x and "INCOMPLETE" not in out_x, "%s %s" % (rcx, out_x[-300:]))
        else:
            check("981aa x-1: matching newer state whose archive is missing: INCOMPLETE, exit 3",
                  rcx == 3 and "archive is missing" in out_x and "INCOMPLETE tickers (1): POUL" in out_x, "%s %s" % (rcx, out_x[-300:]))
    # aa-1 end to end: a forced refresh with the counter missing and a restored marker publishes its fetch
    d3 = tempfile.mkdtemp(); _MADE.append(d3)
    H.store(d3, "POUL", {"1": row("1")}, dict(meta, cid=62), dt.datetime(2022, 1, 1), None, 20)
    os.remove(os.path.join(d3, "_state", "_generation")) if os.path.exists(os.path.join(d3, "_state", "_generation")) else None
    def hv(sym, base, since, get, **k):
        return {"2": row("2")}, dict(meta, cid=62)
    tbl3 = os.path.join(d3, "t.tsv")
    with um_patch(H, "harvest_ticker", hv), contextlib.redirect_stdout(io.StringIO()) as buf:
        rc = H.main(["--tickers", "POUL", "--out", d3, "--pause", "0", "--force", "--table", tbl3, "--since", "2022-01-01"])
    published = H.load_existing(os.path.join(d3, "POUL.jsonl"))
    check("981aa aa-1: the forced refresh published its fetched row (not silent success without it)",
          "2" in published and rc == 0, "%s %s %s" % (rc, sorted(published), buf.getvalue()[-300:]))
    st3 = json.load(open(os.path.join(d3, "_state", "POUL.json")))
    check("981aa aa-1: the new marker's generation is above the restored one", st3.get("fetch_started", 0) > 20, str(st3))


def test_981ac_findings():
    import contextlib
    import io
    import unittest.mock as um
    dt_ = dt.datetime.strptime
    # ac-1 (CWE-59): the staging file is created exclusively and never follows a planted entry
    d = tempfile.mkdtemp()
    sd = os.path.join(d, "_state")
    os.makedirs(sd)
    victim = os.path.join(d, "victim.txt")
    open(victim, "w").write("KEEP")
    planted = os.path.join(sd, "_generation.%s.tmp" % ("01" * 6))
    if _try_symlink(victim, planted, "981ac ac-1 planted staging symlink"):
        with um.patch.object(H.os, "urandom", lambda n: b"\x01" * n):
            try:
                H.next_generation(d)
                raised = False
            except OSError:
                raised = True
        check("981ac ac-1: a planted staging entry is refused after the collision retries (OSError) and the target is untouched",
              raised and open(victim).read() == "KEEP" and os.path.islink(planted), "raised=%s %r" % (raised, open(victim).read()))
        check("981ac ac-1: no counter was written by the refused call", not os.path.exists(os.path.join(sd, "_generation")))
    if _try_symlink(victim, os.path.join(sd, "_generation.tmp"), "981ac ac-1 old-style .tmp symlink"):
        check("981ac ac-1: with the real random names a call succeeds beside a planted old-style .tmp symlink",
              H.next_generation(d) == 1 and open(victim).read() == "KEEP")
        check("981ac ac-1: no staging file is left behind on success", not [n for n in os.listdir(sd) if n.endswith(".tmp") and n != "_generation.tmp" and not os.path.islink(os.path.join(sd, n))])
    # ac-1: one collision is retried under another name and then succeeds
    d = tempfile.mkdtemp()
    os.makedirs(os.path.join(d, "_state"))
    seq = iter([b"\x01" * 6, b"\x02" * 6])
    if _try_symlink(victim, os.path.join(d, "_state", "_generation.%s.tmp" % ("01" * 6)), "981ac ac-1 collision symlink"):
        with um.patch.object(H.os, "urandom", lambda n: next(seq)):
            got = H.next_generation(d)
        check("981ac ac-1: a single name collision is retried with another name", got == 1 and open(victim).read() == "KEEP")
    # ac-3: the Superseded error from a real store carries the committed marker's stop reason
    d = tempfile.mkdtemp()
    os.makedirs(os.path.join(d, "_state"))
    open(os.path.join(d, "POUL.jsonl"), "w").close()
    json.dump({"cid": 62, "symbol": "POUL", "base": H.BASE, "since": "2022-01-01", "stopped": "max_pages", "fetch_started": 50, "rows": 0},
              open(os.path.join(d, "_state", "POUL.json"), "w"))
    mt0 = {"cid": 62, "total_elements": 1, "pages_read": 1, "order_ok": True, "stopped": "isLast", "undated": 0, "symbol": "POUL"}
    try:
        H.store(d, "POUL", {}, mt0, dt_("2022-01-01", "%Y-%m-%d"), None, 5)
        sup = None
    except H.Superseded as e:
        sup = e
    check("981ac ac-3: store raises Superseded carrying committed_stopped from the marker", sup is not None and sup.committed_stopped == "max_pages")
    # ac-4: .jsonl namespace is case-insensitive; .tsv stays valid
    out = tempfile.mkdtemp()
    tc = lambda name: H.table_path_conflict(out, ["POUL"], os.path.join(out, name))
    check("981ac ac-4: EXTRA.JSONL, Extra.JsonL and a path below EXTRA.JSONL are refused",
          tc("EXTRA.JSONL") is not None and tc("Extra.JsonL") is not None and tc(os.path.join("EXTRA.JSONL", "r.tsv")) is not None
          and tc("extra.jsonl") is not None)
    check("981ac ac-4: .tsv destinations stay valid in any case", tc("EXTRA.TSV") is None and tc("report.tsv") is None)
    # ac-2: an unordered archive stopped at "reached before --since" keeps its cutoff when a same-cutoff refresh fails
    d = tempfile.mkdtemp()
    sd = os.path.join(d, "_state")
    os.makedirs(sd)
    arch = os.path.join(d, "POUL.jsonl")
    open(arch, "w").write(_OLD_ROW_981AE)
    json.dump({"cid": 62, "symbol": "POUL", "base": H.BASE, "since": "2022-01-01", "stopped": "reached before --since", "rows": 1},
              open(os.path.join(sd, "POUL.json"), "w"))
    mt = {"cid": 62, "total_elements": 1, "pages_read": 1, "order_ok": True, "stopped": "isLast", "undated": 0, "symbol": "POUL"}
    rowx = {"id": "2", "date": "01-Jun-2022 09:00", "headline": "new"}
    real_wa = H.write_atomic
    def failing(path, text):
        if path == arch:
            raise OSError("disk full")
        return real_wa(path, text)
    with um.patch.object(H, "write_atomic", failing):
        try:
            H.store(d, "POUL", {"2": rowx}, mt, dt_("2022-01-01", "%Y-%m-%d"), None, 5)
            failed = False
        except OSError:
            failed = True
    src = json.load(open(os.path.join(sd, "POUL.source.json")))
    check("981ac ac-2: the failed same-cutoff refresh left the state marker removed and the cutoff on the source record",
          failed and not os.path.exists(os.path.join(sd, "POUL.json")) and src.get("archive_since") == "2022-01-01" and src.get("archive_legacy") is True, str(src))
    try:
        H.store(d, "POUL", {"2": rowx}, mt, dt_("2023-01-01", "%Y-%m-%d"), None, 6)
        narrowed = True
    except H.Superseded:
        narrowed = False
    check("981ac ac-2: a later --since 2023-01-01 run is refused and the 2022 row stays", narrowed is False
          and open(arch).read() == _OLD_ROW_981AE)
    # an ORDERED marker (integer fetch_started) with that stop reason is not recorded as a legacy cutoff
    d2 = tempfile.mkdtemp()
    os.makedirs(os.path.join(d2, "_state"))
    open(os.path.join(d2, "POUL.jsonl"), "w").write(_OLD_ROW_981AE)
    json.dump({"cid": 62, "symbol": "POUL", "base": H.BASE, "since": "2022-01-01", "stopped": "reached before --since", "fetch_started": 3, "rows": 1},
              open(os.path.join(d2, "_state", "POUL.json"), "w"))
    with um.patch.object(H, "write_atomic", lambda path, text: (_ for _ in ()).throw(OSError("x")) if path.endswith("POUL.jsonl") else real_wa(path, text)):
        try:
            H.store(d2, "POUL", {"2": rowx}, mt, dt_("2022-01-01", "%Y-%m-%d"), None, 5)
        except OSError:
            pass
    src2 = json.load(open(os.path.join(d2, "_state", "POUL.source.json")))
    check("981ac ac-2: an ordered marker is not recorded as a legacy cutoff", "archive_since" not in src2, str(src2))
    # control: the marker itself is still NOT complete (skip check unchanged) and an ordered marker is untouched
    # 981ad ad-7: the request uses H.BASE (the marker's base), so the stop reason is what decides
    ns = type("NS", (), {"since": "2022-01-01", "base": H.BASE, "out": d})()
    json.dump({"cid": 62, "symbol": "POUL", "base": H.BASE, "since": "2022-01-01", "stopped": "reached before --since", "rows": 1},
              open(os.path.join(sd, "POUL.json"), "w"))
    open(arch, "w").write(_OLD_ROW_981AE)   # archive present (earlier store left it)
    with contextlib.redirect_stdout(io.StringIO()):
        skip = H._skip_decision(ns, "POUL", os.path.join(sd, "POUL.json"))
    check("981ac ac-2 control: the legacy stop reason is still not a completed marker (no skip)", skip is False)
    json.dump({"cid": 62, "symbol": "POUL", "base": H.BASE, "since": "2022-01-01", "stopped": "isLast", "rows": 1},
              open(os.path.join(sd, "POUL.json"), "w"))
    with contextlib.redirect_stdout(io.StringIO()):
        skip2 = H._skip_decision(ns, "POUL", os.path.join(sd, "POUL.json"))
    check("981ad ad-7: the same marker with stopped=isLast DOES skip (so the control above tests the stop reason)", skip2 is True)
    # 981ad ad-3: an unordered max_pages marker (left by an earlier version) keeps its cutoff too
    d3 = tempfile.mkdtemp()
    sd3 = os.path.join(d3, "_state")
    os.makedirs(sd3)
    arch3 = os.path.join(d3, "POUL.jsonl")
    open(arch3, "w").write(_OLD_ROW_981AE)
    json.dump({"cid": 62, "symbol": "POUL", "base": H.BASE, "since": "2022-01-01", "stopped": "max_pages", "rows": 1},
              open(os.path.join(sd3, "POUL.json"), "w"))
    def failing3(path, text):
        if path == arch3:
            raise OSError("disk full")
        return real_wa(path, text)
    with um.patch.object(H, "write_atomic", failing3):
        try:
            H.store(d3, "POUL", {"2": rowx}, mt, dt_("2022-01-01", "%Y-%m-%d"), None, 5)
            failed3 = False
        except OSError:
            failed3 = True
    src3 = json.load(open(os.path.join(sd3, "POUL.source.json")))
    check("981ad ad-3: a failed same-cutoff refresh of a max_pages archive leaves the 2022 cutoff on the source record",
          failed3 and not os.path.exists(os.path.join(sd3, "POUL.json")) and src3.get("archive_since") == "2022-01-01"
          and src3.get("archive_legacy") is True, str(src3))
    try:
        H.store(d3, "POUL", {"2": rowx}, mt, dt_("2023-01-01", "%Y-%m-%d"), None, 6)
        narrowed3 = True
    except H.Superseded:
        narrowed3 = False
    check("981ad ad-3: a later 2023-01-01 run is refused and the 2022 row stays", narrowed3 is False and open(arch3).read() == _OLD_ROW_981AE)
    # a max_pages marker must not LIFT the source record's older cutoff (981ab ab-1 kept): the source
    # record from the failed 2022 refresh above says 2022; a marker now says 2023; a 2023 run is still refused
    json.dump({"cid": 62, "symbol": "POUL", "base": H.BASE, "since": "2023-01-01", "stopped": "max_pages", "rows": 1},
              open(os.path.join(sd3, "POUL.json"), "w"))
    try:
        H.store(d3, "POUL", {"2": rowx}, mt, dt_("2023-01-01", "%Y-%m-%d"), None, 7)
        lifted = True
    except H.Superseded:
        lifted = False
    check("981ad ad-3: a later-cutoff max_pages marker does not lift the source record's 2022 cutoff (2023 run refused, row kept)",
          lifted is False and open(arch3).read() == _OLD_ROW_981AE)
    d4 = tempfile.mkdtemp()
    os.makedirs(os.path.join(d4, "_state"))
    open(os.path.join(d4, "POUL.jsonl"), "w").write(_OLD_ROW_981AE)
    json.dump({"cid": 62, "symbol": "POUL", "base": H.BASE, "since": "2022-01-01", "stopped": "max_pages", "rows": 1},
              open(os.path.join(d4, "_state", "POUL.json"), "w"))
    try:
        H.store(d4, "POUL", {"2": rowx}, mt, dt_("2023-01-01", "%Y-%m-%d"), None, 5)
        direct = True
    except H.Superseded:
        direct = False
    check("981ad ad-3 control: a direct 2023-01-01 run against the max_pages marker is refused (unchanged)", direct is False)
    # ac-3: superseded result needs a completed stop reason
    for stopped, want_rc in (("isLast", 0), ("empty page", 0), ("max_pages", 3), (None, 3)):
        d = tempfile.mkdtemp()
        os.makedirs(os.path.join(d, "_state"))
        open(os.path.join(d, "POUL.jsonl"), "w").close()
        def sup_store(*a, **k):
            raise H.Superseded("a newer fetch of POUL is already published", committed_since="2022-01-01",
                               committed_base=H.BASE, committed_cid=62, committed_stopped=stopped)
        o_get, o_st = H.http_get, H.store
        H.http_get, H.store = fake([[item(1, "10-Jun-2023 09:00")]]), sup_store
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                rc = H.main(["--tickers", "POUL", "--out", d, "--pause", "0", "--since", "2022-01-01"])
        finally:
            H.http_get, H.store = o_get, o_st
        out_txt = buf.getvalue()
        check("981ac ac-3: superseded by a marker stopped=%r exits %d" % (stopped, want_rc), rc == want_rc, out_txt[-300:])
        if want_rc == 3:
            check("981ac ac-3: stopped=%r is listed INCOMPLETE and not reported as published-by-another" % (stopped,),
                  "INCOMPLETE tickers (1): POUL" in out_txt and "not a completed run" in out_txt and "is not published" not in out_txt, out_txt[-300:])


def test_981ad_lock_fallback_and_marker_scan():
    import threading
    import unittest.mock as um
    # ad-1: without fcntl a second writer for one ticker is serialised, not silently unlocked
    d = tempfile.mkdtemp()
    with um.patch.object(H, "fcntl", None), um.patch.object(H, "LOCK_WAIT_S", 0.3):
        order = []
        a_in, a_go = threading.Event(), threading.Event()
        def wa():
            with H.ticker_lock(d, "POUL"):
                order.append("A in")
                a_in.set()
                a_go.wait(5)
                order.append("A out")
        ta = threading.Thread(target=wa)
        ta.start()
        a_in.wait(5)
        err = None
        try:
            with H.ticker_lock(d, "POUL"):
                order.append("B in (wrong)")
        except OSError as e:
            err = e
        check("981ad ad-1: no fcntl, a second writer of the same ticker cannot enter while the first holds the lock (OSError after the wait)",
              isinstance(err, OSError) and "B in (wrong)" not in order, str((err, order)))
        with H.ticker_lock(d, "OTHR"):
            other_ok = True
        check("981ad ad-1: a different ticker is not blocked", other_ok)
        a_go.set()
        ta.join()
        with H.ticker_lock(d, "POUL"):
            again = True
        check("981ad ad-1: after the first writer leaves the lock file is gone and the ticker can be locked again",
              again and not os.path.exists(os.path.join(d, "_state", "POUL.lock.excl")))
        # the publication path fails the ticker before touching state when the lock cannot be taken
        os.makedirs(os.path.join(d, "_state"), exist_ok=True)
        open(os.path.join(d, "_state", "POUL.lock.excl"), "w").close()   # another run holds it
        mt = {"cid": 62, "total_elements": 1, "pages_read": 1, "order_ok": True, "stopped": "isLast", "undated": 0, "symbol": "POUL"}
        try:
            H.store(d, "POUL", {"2": {"id": "2", "date": "01-Jun-2022 09:00", "headline": "n"}}, mt,
                    dt.datetime.strptime("2022-01-01", "%Y-%m-%d"), None, 5)
            stored = True
        except OSError:
            stored = False
        check("981ad ad-1: store() refuses (OSError) and writes neither archive nor state while the lock is held elsewhere",
              stored is False and not os.path.exists(os.path.join(d, "POUL.jsonl"))
              and not os.path.exists(os.path.join(d, "_state", "POUL.json")))
    # survivor proof: O_NOFOLLOW at the staging open is redundant, O_CREAT|O_EXCL already refuses a symlink
    # (dangling or to a file) at the final component and never writes through it, so removing O_NOFOLLOW
    # changes no behaviour and no test can tell the two apart; this check pins the O_EXCL property itself
    dz = tempfile.mkdtemp()
    victim = os.path.join(dz, "victim.txt")
    open(victim, "w").write("keep")
    for target in (victim, os.path.join(dz, "missing.txt")):
        lk = os.path.join(dz, "stage.tmp")
        if not _try_symlink(target, lk, "981ad survivor proof: O_EXCL refuses a symlink staging name"):
            continue
        try:
            os.open(lk, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
            refused = False
        except FileExistsError:
            refused = True
        os.remove(lk)
        check("981ad survivor proof: O_CREAT|O_EXCL alone refuses a symlink staging name (%s target)" % ("existing" if target == victim else "dangling"),
              refused and open(victim).read() == "keep" and not os.path.exists(os.path.join(dz, "missing.txt")))
    # the direct-child .jsonl rule (981ac ac-4) answers with its own reason for an upper-case extension;
    # without .lower() that branch is skipped and the later first-component rule answers with another reason
    do = tempfile.mkdtemp()
    r_up = H.table_path_conflict(do, ["POUL"], os.path.join(do, "REPORT.JSONL"))
    check("981ad survivor: an upper-case .JSONL report directly in --out is refused by the direct-child rule (its own reason)",
          r_up is not None and r_up.startswith("a .jsonl file directly in --out"), str(r_up))
    # ad-2: a marker nested past the JSON depth limit does not stop reservation
    d2 = tempfile.mkdtemp()
    sd = os.path.join(d2, "_state")
    os.makedirs(sd)
    with open(os.path.join(sd, "DEEP.json"), "w") as f:
        f.write("[" * 200000 + "]" * 200000)
    json.dump({"fetch_started": 41}, open(os.path.join(sd, "GOOD.json"), "w"))
    try:
        g = H.next_generation(d2)
    except RecursionError:
        g = "RecursionError"
    check("981ad ad-2: an undecodable (too deeply nested) marker is skipped; the valid marker still sets the floor (42)", g == 42, str(g))


def test_981ae_ae1_directory_fsync_platform_aware():
    d = tempfile.mkdtemp()
    real_open = os.open
    dir_opens = []
    scratch = os.path.join(d, "scratch.bin")
    open(scratch, "wb").close()
    def spy(path, flags, *a, **k):
        if isinstance(path, str) and os.path.isdir(path):
            dir_opens.append(path)
            if H._DIR_FSYNC is False:
                raise PermissionError(13, "Windows cannot open a directory", path)
            # 981af af-8: the simulated POSIX arm stubs the directory open (a scratch file stands
            # in, so its fsync and close are real calls on a valid fd); a real directory is never
            # opened here, which Windows would refuse
            return real_open(scratch, os.O_RDONLY | getattr(os, "O_BINARY", 0))
        return real_open(path, flags, *a, **k)
    old = H._DIR_FSYNC
    os.open = spy
    try:
        H._DIR_FSYNC = False
        H._fsync_dir(d)
        gen_no = H.next_generation(d)
        n_no = len(dir_opens)
        H._DIR_FSYNC = True
        H._fsync_dir(d)
        gen_yes = H.next_generation(d)
        n_yes = len(dir_opens)
    finally:
        os.open = real_open
        H._DIR_FSYNC = old
    check("981ae ae-1: with the Windows policy no directory is opened, next_generation still returns", n_no == 0 and isinstance(gen_no, int), str((n_no, gen_no)))
    check("981ae ae-1: with the POSIX policy the directory is synced (opened) by both paths", n_yes >= 2 and gen_yes == gen_no + 1, str((n_yes, gen_yes, gen_no)))
    import importlib.util
    import unittest.mock as _um2
    def load_as(name):
        spec = importlib.util.spec_from_file_location("h_ae1_" + name, os.path.join(os.path.dirname(os.path.abspath(__file__)), "harvest_mubasher_announcements.py"))
        m = importlib.util.module_from_spec(spec)
        with _um2.patch.object(os, "name", name):
            spec.loader.exec_module(m)
        return m
    check("981ae ae-1: the default policy is off for os.name nt and on for posix",
          load_as("nt")._DIR_FSYNC is False and load_as("posix")._DIR_FSYNC is True)


def test_981ae_ae2_generation_lock_without_fcntl():
    import threading
    d = tempfile.mkdtemp()
    old_f, old_w = H.fcntl, H.LOCK_WAIT_S
    H.fcntl = None
    try:
        got = []
        ths = [threading.Thread(target=lambda: got.append(H.next_generation(d))) for _ in range(8)]
        for t in ths: t.start()
        for t in ths: t.join()
        check("981ae ae-2: 8 concurrent reservations with no fcntl are distinct and consecutive", sorted(got) == list(range(1, 9)), str(sorted(got)))
        check("981ae ae-2: the lock file is removed afterwards", not os.path.exists(os.path.join(d, "_state", "_generation.lock.excl")))
        open(os.path.join(d, "_state", "_generation.lock.excl"), "w").close()
        H.LOCK_WAIT_S = 0.2
        try:
            H.next_generation(d); raised = False
        except OSError:
            raised = True
        check("981ae ae-2: a held lock makes next_generation fail with OSError, not proceed unlocked", raised)
        check("981ae ae-2: the counter is unchanged after the refusal", open(os.path.join(d, "_state", "_generation")).read().strip() == "8")
    finally:
        H.fcntl, H.LOCK_WAIT_S = old_f, old_w


def test_981ae_ae3_recursion_markers():
    deep = "[" * 200000 + "]" * 200000
    since = dt.datetime(2022, 1, 1)
    meta = {"symbol": "DPX", "cid": 62, "pages_read": 1, "total_elements": 1,
            "order_ok": True, "stopped": "isLast", "undated": 0}
    rows = {"1": H.to_row(item(1, "01-Jan-2023 09:00"))}
    d = tempfile.mkdtemp()
    H.store(d, "DPX", rows, meta, since, H.BASE)
    sp = os.path.join(d, "_state", "DPX.json")
    with open(sp, "w") as f:
        f.write(deep)
    ns = type("A", (), {})(); ns.since, ns.base, ns.out = "2022-01-01", H.BASE, d
    try:
        sk = H._skip_decision(ns, "DPX", sp)
    except RecursionError:
        sk = "RecursionError"
    check("981ae ae-3: _skip_decision treats a too-deep marker as not skippable", sk is False, str(sk))
    try:
        om = H._old_marker(d, "DPX", "2022-01-01", H.BASE)
    except RecursionError:
        om = "RecursionError"
    check("981ae ae-3: _old_marker treats a too-deep marker as absent", om is False, str(om))
    try:
        cr = H.count_row(d, "DPX")
        cr_ok = "state unreadable" in str(cr.get("stop_reason"))
    except RecursionError:
        cr_ok = False
    check("981ae ae-3: count_row gives a reason-only row for a too-deep marker", cr_ok)
    try:
        H.store(d, "DPX", rows, meta, since, H.BASE)
        st_res = "stored"
    except RecursionError:
        st_res = "RecursionError"
    except Exception as e:
        st_res = "other:" + type(e).__name__
    check("981ae ae-3: store with a too-deep marker does not raise RecursionError", st_res != "RecursionError", st_res)
    # the same for the source record
    d2 = tempfile.mkdtemp()
    H.store(d2, "DPX", rows, meta, since, H.BASE)
    with open(os.path.join(d2, "_state", "DPX.source.json"), "w") as f:
        f.write(deep)
    try:
        H.store(d2, "DPX", rows, meta, since, H.BASE)
        st2 = "ok"
    except RecursionError:
        st2 = "RecursionError"
    except Exception as e:
        st2 = "other"
    check("981ae ae-3: store with a too-deep source record does not raise RecursionError", st2 != "RecursionError", st2)


def test_981ae_ae3_skip_paths():
    import contextlib, io
    deep = "[" * 200000 + "]" * 200000
    pages = [[item(3, "03-Jan-2023 09:00")]]
    def fake(pgs):
        it = iter(pgs)
        return lambda url, *a, **k: {"content": next(it, []), "last": True, "totalElements": 1} if False else None
    d = tempfile.mkdtemp()
    since = dt.datetime(2022, 1, 1)
    meta = {"symbol": "POUL", "cid": 62, "pages_read": 1, "total_elements": 1,
            "order_ok": True, "stopped": "isLast", "undated": 0}
    H.store(d, "POUL", {"3": H.to_row(item(3, "03-Jan-2023 09:00"))}, meta, since, H.BASE)
    sp = os.path.join(d, "_state", "POUL.json")
    ns = type("A", (), {})(); ns.since, ns.base, ns.out = "2022-01-01", H.BASE, d
    check("981ae ae-3: control, the stored state skips", H._skip_decision(ns, "POUL", sp) is True)
    real_load, n = H.json.load, [0]
    def load(f, *a, **k):
        r = real_load(f, *a, **k)
        n[0] += 1
        if n[0] == 1:
            with open(sp, "w") as g:
                g.write(deep)
        return r
    H.json.load = load
    try:
        try:
            sk = H._skip_decision(ns, "POUL", sp)
        except RecursionError:
            sk = "RecursionError"
    finally:
        H.json.load = real_load
    check("981ae ae-3: a marker that turns too deep between the two skip reads is not skipped", sk is False, str(sk))
    # the final republish check in main
    d3 = tempfile.mkdtemp()
    H.store(d3, "POUL", {"3": H.to_row(item(3, "03-Jan-2023 09:00"))}, meta, since, H.BASE)
    with open(os.path.join(d3, "_state", "POUL.json"), "w") as g:
        g.write(deep)
    o_sd = H._skip_decision
    H._skip_decision = lambda a, sym, sp: True
    try:
        with contextlib.redirect_stdout(io.StringIO()) as buf:
            try:
                rc = H.main(["--tickers", "POUL", "--out", d3, "--pause", "0", "--since", "2022-01-01"])
            except RecursionError:
                rc = "RecursionError"
    finally:
        H._skip_decision = o_sd
    check("981ae ae-3: the final skipped-ticker recheck treats a too-deep marker as not matching (rc 3)", rc == 3, str(rc))


def test_981ae_ae4_earliest_legacy_cutoff():
    mt = {"symbol": "POUL", "cid": 62, "pages_read": 1, "total_elements": 1,
          "order_ok": True, "stopped": "isLast", "undated": 0}
    rowx = H.to_row(item(2, "05-Mar-2023 09:00"))
    old_row = _OLD_ROW_981AE
    def setup(marker):
        d = tempfile.mkdtemp()
        sd = os.path.join(d, "_state")
        os.makedirs(sd)
        open(os.path.join(d, "POUL.jsonl"), "w").write(old_row)
        base = {"cid": 62, "symbol": "POUL", "base": H.BASE, "rows": 1}
        json.dump(dict(base, **marker), open(os.path.join(sd, "POUL.json"), "w"))
        json.dump(dict(base, archive_since="2022-01-01", archive_legacy=True),
                  open(os.path.join(sd, "POUL.source.json"), "w"))
        return d
    since23 = dt.datetime(2023, 1, 1)
    d = setup({"since": "2023-01-01", "stopped": H.LEGACY_STOP})
    try:
        H.store(d, "POUL", {"2": rowx}, mt, since23, None, 5)
        narrowed = True
    except H.Superseded:
        narrowed = False
    check("981ae ae-4: a restored unordered 'reached before --since' 2023 marker does not lift the source record's 2022 cutoff (refused, 2022 row kept)",
          narrowed is False and open(os.path.join(d, "POUL.jsonl")).read() == _OLD_ROW_981AE)
    d = setup({"since": "2023-01-01", "stopped": "isLast", "fetch_started": 3})
    try:
        H.store(d, "POUL", {"2": rowx}, mt, since23, None, 5)
        ok = True
    except H.Superseded:
        ok = False
    check("981ae ae-4: a valid completed ordered 2023 marker stays authoritative (the 2023 run is accepted)", ok is True)
    d = setup({"since": "2023-01-01", "stopped": "isLast"})
    try:
        H.store(d, "POUL", {"2": rowx}, mt, since23, None, 5)
        un = True
    except H.Superseded:
        un = False
    check("981ae ae-4: a completed but UNORDERED 2023 marker is not authoritative (refused, 2022 row kept)",
          un is False and open(os.path.join(d, "POUL.jsonl")).read() == _OLD_ROW_981AE)
    d = setup({"since": "2022-01-01", "stopped": H.LEGACY_STOP})
    json.dump({"cid": 62, "symbol": "POUL", "base": H.BASE, "rows": 1, "archive_since": "2023-01-01", "archive_legacy": True},
              open(os.path.join(d, "_state", "POUL.source.json"), "w"))
    try:
        H.store(d, "POUL", {"2": rowx}, mt, since23, None, 5)
        lat = True
    except H.Superseded:
        lat = False
    check("981ae ae-4: a LATER source-record cutoff does not lift an earlier marker cutoff (2022 kept, 2023 run refused)",
          lat is False and open(os.path.join(d, "POUL.jsonl")).read() == _OLD_ROW_981AE)
    # the recorded cutoff after a failed same-cutoff refresh is the EARLIER one (2022), not the later source value
    real_wa = H.write_atomic
    arch = os.path.join(d, "POUL.jsonl")
    def failing(path, text):
        if path == arch:
            raise OSError("disk full")
        return real_wa(path, text)
    H.write_atomic = failing
    try:
        try:
            H.store(d, "POUL", {"2": rowx}, mt, dt.datetime(2022, 1, 1), None, 6)
        except OSError:
            pass
    finally:
        H.write_atomic = real_wa
    srcd = json.load(open(os.path.join(d, "_state", "POUL.source.json")))
    check("981ae ae-4: the cutoff recorded on the source record is the earliest of marker and source (2022-01-01)",
          srcd.get("archive_since") == "2022-01-01", str(srcd))


def test_981ae_ae5_report_base():
    import contextlib, io
    since = dt.datetime(2022, 1, 1)
    meta = {"symbol": "POUL", "cid": 62, "pages_read": 1, "total_elements": 1,
            "order_ok": True, "stopped": "isLast", "undated": 0}
    d = tempfile.mkdtemp()
    H.store(d, "POUL", {"3": H.to_row(item(3, "03-Jan-2023 09:00"))}, meta, since, H.BASE)
    r_ok = H.count_row(d, "POUL", None, "2022-01-01", H.BASE)
    check("981ae ae-5: a matching base still produces counts", "cid" in r_ok, str(r_ok))
    r_bad = H.count_row(d, "POUL", None, "2022-01-01", "https://other.example/api")
    check("981ae ae-5: another requested base gives a reason-only row", "cid" not in r_bad and "source differs" in r_bad.get("stop_reason", ""), str(r_bad))
    check("981ae ae-5: no requested base keeps the old behaviour", "cid" in H.count_row(d, "POUL", None, "2022-01-01"))
    unpub = {}
    with contextlib.redirect_stdout(io.StringIO()):
        H.write_table(d, ["POUL"], os.path.join(d, "rep.tsv"), None, "2022-01-01", unpub, "https://other.example/api")
    check("981ae ae-5: write_table marks the ticker unpublished (incomplete)", "POUL" in unpub, str(unpub))
    unpub2 = {}
    with contextlib.redirect_stdout(io.StringIO()):
        H.write_table(d, ["POUL"], os.path.join(d, "rep2.tsv"), None, "2022-01-01", unpub2, H.BASE)
    check("981ae ae-5: a matching base is not unpublished", unpub2 == {}, str(unpub2))
    # 981ah ah-8: the publication matches the requested base through the final skip recheck; its
    # base changes just before the REAL report read. The row must then carry no counts and the source
    # mismatch, which only happens when main forwards the requested base to write_table.
    o_sd, o_wt = H._skip_decision, H.write_table
    H._skip_decision = lambda a_, sym, sp: True
    def swap_then_write(out_dir, syms, path, failed=None, since=None, unpublished=None, base=None):
        spx = os.path.join(out_dir, "_state", "POUL.json")
        st_ = json.load(open(spx))
        st_["base"] = "https://other.example/api"       # another run published from another source
        json.dump(st_, open(spx, "w"))
        return o_wt(out_dir, syms, path, failed, since, unpublished, base)
    since_dt = since
    H.write_table = swap_then_write
    tsv = os.path.join(d, "rep3.tsv")
    try:
        with contextlib.redirect_stdout(io.StringIO()) as buf:
            rc = H.main(["--tickers", "POUL", "--out", d, "--pause", "0", "--since", "2022-01-01",
                         "--base", H.BASE, "--table", tsv])
    finally:
        H._skip_decision, H.write_table = o_sd, o_wt
    ttxt = open(tsv, encoding="utf-8").read()
    check("981ah ah-8: main forwards the requested base at report time (rc 3, row reason-only, source mismatch)",
          rc == 3 and "source differs" in ttxt and "rows_since_2022" not in ttxt.split("\n")[1:2].__str__() , str((rc, ttxt[:300], buf.getvalue()[-300:])))


def test_981ae_ae6_other_drive():
    import unittest.mock as um
    d = tempfile.mkdtemp()
    open(os.path.join(d, "POUL.jsonl"), "w").write("")
    other = tempfile.mkdtemp()
    link = os.path.join(other, "rep.tsv")
    plain = os.path.join(other, "plain.tsv")
    def bad_rel(*a, **k):
        raise ValueError("path is on mount 'D:', start on mount 'C:'")
    with um.patch.object(os.path, "relpath", bad_rel):
        try:
            r_plain = H.table_path_conflict(d, ["POUL"], plain)
        except ValueError:
            r_plain = "ValueError"
    check("981ae ae-6: a report on another drive (relpath ValueError) is outside the namespace and allowed", r_plain is None, str(r_plain))
    # 981af af-9: only the symlink assertions below need symlink support (skipped and reported otherwise)
    if _try_symlink(os.path.join(d, "POUL.jsonl"), link, "981ae ae-6 symlink to a harvest file"):
        with um.patch.object(os.path, "relpath", bad_rel):
            try:
                r_link = H.table_path_conflict(d, ["POUL"], link)
            except ValueError:
                r_link = "ValueError"
        check("981ae ae-6: a symlink on another drive that resolves to a harvest file is still refused (resolved alias)",
              isinstance(r_link, str) and r_link != "ValueError", str(r_link))
    d2 = tempfile.mkdtemp()
    target = os.path.join(other, "real_archive.jsonl")
    open(target, "w").write("")
    if _try_symlink(target, os.path.join(d2, "POUL.jsonl"), "981ae ae-6 symlinked archive"):
        with um.patch.object(os.path, "relpath", bad_rel):
            try:
                r_al = H.table_path_conflict(d2, ["POUL"], target)
            except ValueError:
                r_al = "ValueError"
        check("981ae ae-6: a report that IS the real file behind a symlinked archive (other drive) is refused by the alias check",
              isinstance(r_al, str) and r_al.startswith("the harvest file"), str(r_al))


def test_981ae_ae7_readme_mktemp_guarded():
    txt = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "docs", "disclosure_harvest", "README.md"), encoding="utf-8").read()
    lines = [l for l in txt.split("\n") if "=$(mktemp -d" in l]
    bad = [l for l in lines if not ("|| exit 1" in l or "&& python3" in l)]
    check("981ae ae-7: every README mktemp -d assignment (found %d) stops on failure or chains the harvest with &&" % len(lines),
          len(lines) >= 3 and not bad, str(bad))
    check("981ae ae-7: no README harvest command embeds $(mktemp -d ...) in --out", '--out "$(mktemp' not in txt)


def test_981af_findings():
    # af-1: deeply nested archive lines do not abort the read
    d = tempfile.mkdtemp()
    ap_ = os.path.join(d, "POUL.jsonl")
    ok1 = b'{"id": "1", "date": "01-Mar-2023 09:00", "headline": "ok"}\n'
    ok2 = b'{"id": "4", "date": "02-Mar-2023 09:00", "headline": "ok too"}\n'
    too_deep = b'{"id": "2", "x": ' + b"[" * 200000 + b"]" * 200000 + b"}\n"       # the decoder itself raises RecursionError
    mid_deep = b'{"id": "3", "x": ' + b"[" * 400 + b"]" * 400 + b"}\n"             # decodes, _text_ok_rec exceeds the limit
    with open(ap_, "wb") as f:
        f.write(ok1 + too_deep + mid_deep + ok2)
    rej = []
    try:
        got = H.load_existing(ap_, rej)
        err = None
    except RecursionError as e:
        got, err = {}, e
    check("981af af-1: a deeply nested line does not raise out of load_existing", err is None, repr(err))
    check("981af af-1: valid lines before and after are kept", sorted(got) == ["1", "4"], str(sorted(got)))
    check("981af af-1: both deep lines are rejected and recorded with their line numbers and reason",
          rej == [(2, "nested too deeply"), (3, "nested too deeply")], str(rej))
    check("981af af-1: _text_ok is False (not an exception) for a value nested past the limit",
          H._text_ok(json.loads(mid_deep.decode())) is False and H._text_ok({"a": ["b"]}) is True)

    # af-2: the parent of every newly created directory is synced
    root = tempfile.mkdtemp()
    synced = []
    orig_sync = H._sync_directory
    H._sync_directory = lambda path: synced.append(os.path.abspath(path))
    try:
        H._makedirs_synced(os.path.join(root, "ann2", "_state"))
        first = list(synced)
        del synced[:]
        H._makedirs_synced(os.path.join(root, "ann2", "_state"))
        again = list(synced)
        del synced[:]
        meta = {"cid": 62, "total_elements": 1, "pages_read": 1, "order_ok": True, "stopped": "isLast", "undated": 0, "symbol": "POUL"}
        root2 = tempfile.mkdtemp()
        H.store(os.path.join(root2, "ann2"), "POUL", [], meta, H.parse_date("01-Jan-2022 00:00"))
        stored = list(synced)
    finally:
        H._sync_directory = orig_sync
    check("981af af-2: a fresh ann2/_state syncs ROOT (the parent of ann2) and ann2 (the parent of _state), in order",
          first == [os.path.abspath(root), os.path.abspath(os.path.join(root, "ann2"))], str(first))
    # 981ah ah-5 changed this check: an existing directory is not itself synced again, but its
    # PARENT is (the entry naming it may never have been persisted if an earlier sync failed)
    check("981af af-2 / 981ah ah-5: an existing directory is not synced itself; only its parent is",
          again == [os.path.abspath(os.path.join(root, "ann2"))], str(again))
    check("981af af-2: a fresh store() into ROOT/ann2 syncs ROOT",
          os.path.abspath(root2) in stored[:2], str(stored[:4]))


    # af-3: stale generation lock recovery; a live holder still excludes
    import subprocess
    import time as _t
    import unittest.mock as um
    def lockfile(dd):
        sd = os.path.join(dd, "_state")
        os.makedirs(sd, exist_ok=True)
        return os.path.join(sd, "_generation.lock.excl")
    with um.patch.object(H, "fcntl", None), um.patch.object(H, "LOCK_WAIT_S", 0.3):
        done = subprocess.run([sys.executable, "-c", "import os;print(os.getpid())"], capture_output=True, text=True)
        dead_pid = int(done.stdout.strip())
        d1 = tempfile.mkdtemp()
        open(lockfile(d1), "w").write("%d\n" % dead_pid)
        t0 = _t.monotonic()
        g1 = H.next_generation(d1)
        check("981af af-3: a lock left by a dead owner is recovered at once (no 120 s wait), generation reserved",
              g1 == 1 and _t.monotonic() - t0 < 0.25 and not os.path.exists(lockfile(d1)), str((g1, _t.monotonic() - t0)))
        d2 = tempfile.mkdtemp()
        lf = lockfile(d2)
        open(lf, "w").write("%d\n" % os.getpid())
        old = _t.time() - H.LOCK_STALE_S - 100
        os.utime(lf, (old, old))
        try:
            H.next_generation(d2); r2 = False
        except OSError:
            r2 = True
        check("981af af-3: an OLD lock whose owner pid is alive is not stolen (a live holder excludes)", r2 and os.path.exists(lf))
        d3 = tempfile.mkdtemp()
        lf3 = lockfile(d3)
        open(lf3, "w").close()
        os.utime(lf3, (old, old))
        check("981af af-3: an old lock with no readable owner is recovered", H.next_generation(d3) == 1)
        d4 = tempfile.mkdtemp()
        lf4 = lockfile(d4)
        open(lf4, "w").close()
        try:
            H.next_generation(d4); r4 = False
        except OSError:
            r4 = True
        check("981af af-3: a young lock with no readable owner is not recovered", r4 and os.path.exists(lf4))
        # the put-back: a recovery whose token no longer matches leaves the (newer) lock in place
        d5 = tempfile.mkdtemp()
        lf5 = lockfile(d5)
        open(lf5, "w").write("%d\n" % os.getpid())
        H._recover_stale_lock(lf5, (0, b"other"))
        check("981af af-3: a recovery that grabbed a different lock than the one judged puts it back",
              os.path.exists(lf5) and open(lf5).read().strip() == str(os.getpid()) and not [x for x in os.listdir(os.path.dirname(lf5)) if ".stale." in x])
        d7 = tempfile.mkdtemp()
        seen = []
        orig_sd = H._sync_directory
        def peek(path):
            lp = os.path.join(d7, "_state", "_generation.lock.excl")
            if os.path.exists(lp):
                seen.append(open(lp).read().strip())
            return orig_sd(path)
        with um.patch.object(H, "_sync_directory", peek):
            H.next_generation(d7)
        check("981af af-3: while held, the exclusive lock file records the owner pid", str(os.getpid()) in seen, str(seen))
    if H.fcntl is not None:
        d6 = tempfile.mkdtemp()
        os.makedirs(os.path.join(d6, "_state"))
        code = ("import fcntl,os,sys,time\n"
                "fd=os.open(sys.argv[1],os.O_RDWR|os.O_CREAT,0o644)\n"
                "fcntl.flock(fd,fcntl.LOCK_EX)\n"
                "print('locked',flush=True)\n"
                "time.sleep(60)\n")
        pr = subprocess.Popen([sys.executable, "-c", code, os.path.join(d6, "_state", "_generation.lock")],
                              stdout=subprocess.PIPE, text=True)
        try:
            pr.stdout.readline()
            with um.patch.object(H, "LOCK_WAIT_S", 0.3):
                try:
                    H.next_generation(d6); live = False
                except OSError:
                    live = True
            check("981af af-3: a live flock holder in another process excludes (OSError after the wait)", live)
            pr.kill()
            pr.wait()
            t0 = _t.monotonic()
            g6 = H.next_generation(d6)
            check("981af af-3: after the holder is killed the OS has released the lock and the next run proceeds at once",
                  g6 == 1 and _t.monotonic() - t0 < 1.0, str((g6, _t.monotonic() - t0)))
        finally:
            if pr.poll() is None:
                pr.kill()
                pr.wait()
    else:
        check("981af af-3: flock arm skipped (no fcntl on this platform)", True)

    import contextlib, io
    # af-5: --table never replaces the ticker list input
    d5 = tempfile.mkdtemp()
    lst = os.path.join(d5, "tick.json")
    body5 = json.dumps({"rows": [{"ticker": "POUL.CA"}]})
    open(lst, "w").write(body5)
    lst2 = os.path.join(d5, "tick.txt")
    open(lst2, "w").write("POUL\n")
    def run5(argv):
        with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
            try:
                return H.main(argv)
            except SystemExit as e:
                return "exit%s" % e.code
    o_hv = H.harvest_ticker
    called5 = []
    H.harvest_ticker = lambda *x, **k: called5.append(1)
    try:
        r5a = run5(["--tickers-json", lst, "--table", lst, "--out", os.path.join(d5, "o"), "--pause", "0"])
        r5b = run5(["--tickers", "@" + lst2, "--table", lst2, "--out", os.path.join(d5, "o"), "--pause", "0"])
        alias = os.path.join(d5, ".", "tick.json")
        r5c = run5(["--tickers-json", lst, "--table", alias, "--out", os.path.join(d5, "o"), "--pause", "0"])
    finally:
        H.harvest_ticker = o_hv
    check("981af af-5: --table naming the --tickers-json file, the @file list, or an alias of it is refused before harvesting, list intact",
          r5a == "exit2" and r5b == "exit2" and r5c == "exit2" and not called5
          and open(lst).read() == body5 and open(lst2).read() == "POUL\n", str((r5a, r5b, r5c, called5)))
    hl = os.path.join(d5, "hard.json")
    try:
        os.link(lst, hl)
    except (OSError, NotImplementedError, AttributeError):
        hl = None
    if hl is not None:
        H.harvest_ticker = lambda *x, **k: called5.append(1)
        try:
            r5d = run5(["--tickers-json", lst, "--table", hl, "--out", os.path.join(d5, "o"), "--pause", "0"])
        finally:
            H.harvest_ticker = o_hv
        check("981af af-5: a hard link to the list file is refused too (same file)", r5d == "exit2" and not called5 and open(lst).read() == body5, str(r5d))
    # af-6: the final skip recheck uses the full completion rule
    def final_rc(mut):
        d6 = tempfile.mkdtemp()
        mt6 = {"symbol": "POUL", "cid": 62, "pages_read": 1, "total_elements": 1, "order_ok": True, "stopped": "isLast", "undated": 0}
        H.store(d6, "POUL", {"3": H.to_row(item(3, "03-Jan-2023 09:00"))}, mt6, dt.datetime(2022, 1, 1), H.BASE, 5)
        sp6 = os.path.join(d6, "_state", "POUL.json")
        st6 = json.load(open(sp6))
        calls = []
        def fake_skip(a_, sym, sp_):
            calls.append(1)
            # the state changes right after the initial skip decision
            if mut == "base": st6["base"] = "http://other.example/x"; json.dump(st6, open(sp6, "w"))
            if mut == "stop": st6["stopped"] = "max_pages"; json.dump(st6, open(sp6, "w"))
            if mut == "archive": os.remove(os.path.join(d6, "POUL.jsonl"))
            if mut == "dirarch":
                os.remove(os.path.join(d6, "POUL.jsonl")); os.mkdir(os.path.join(d6, "POUL.jsonl"))
            return True
        o_sd2 = H._skip_decision
        H._skip_decision = fake_skip
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                return H.main(["--tickers", "POUL", "--out", d6, "--pause", "0", "--since", "2022-01-01"])
        finally:
            H._skip_decision = o_sd2
    rcs = {m: final_rc(m) for m in ("none", "base", "stop", "archive", "dirarch")}
    check("981af af-6: the final recheck passes an unchanged publication (rc 0) and marks a changed base, non-terminal stop, missing or non-regular archive incomplete (rc 3)",
          rcs == {"none": 0, "base": 3, "stop": 3, "archive": 3, "dirarch": 3}, str(rcs))
    # af-4: an earlier NONLEGACY source cutoff does not lift an unordered completed marker's refusal
    import unittest.mock as um
    mt4 = {"symbol": "POUL", "cid": 62, "pages_read": 1, "total_elements": 1, "order_ok": True, "stopped": "isLast", "undated": 0}
    d4 = tempfile.mkdtemp()
    sd4 = os.path.join(d4, "_state")
    os.makedirs(sd4)
    open(os.path.join(d4, "POUL.jsonl"), "w").write(_OLD_ROW_981AE)
    base4 = {"cid": 62, "symbol": "POUL", "base": H.BASE, "rows": 1}
    json.dump(dict(base4, since="2022-01-01", stopped="isLast"), open(os.path.join(sd4, "POUL.json"), "w"))        # unordered completed, 2022
    json.dump(dict(base4, archive_since="2021-01-01", archive_legacy=False), open(os.path.join(sd4, "POUL.source.json"), "w"))
    row4 = {"2": H.to_row(item(2, "05-Mar-2023 09:00"))}
    real_wa = H.write_atomic
    def failing(path, text):
        if path.endswith(".jsonl"):
            raise OSError("simulated archive replacement failure")
        return real_wa(path, text)
    with um.patch.object(H, "write_atomic", failing):
        try:
            H.store(d4, "POUL", row4, mt4, dt.datetime(2021, 1, 1), None, 7)
            failed4 = False
        except OSError:
            failed4 = True
    src4 = json.load(open(os.path.join(sd4, "POUL.source.json")))
    check("981af af-4: the failed same-cutoff refresh leaves the source record legacy (the refusal persists), earliest cutoff kept",
          failed4 and src4.get("archive_legacy") is True and src4.get("archive_since") == "2021-01-01", str((failed4, src4)))
    try:
        H.store(d4, "POUL", row4, mt4, dt.datetime(2023, 1, 1), None, 8)
        narrowed4 = True
    except H.Superseded:
        narrowed4 = False
    check("981af af-4: a later 2023 publication is still refused and the archive rows are kept",
          narrowed4 is False and open(os.path.join(d4, "POUL.jsonl")).read() == _OLD_ROW_981AE)


def test_981ag_findings():
    import contextlib, io, unittest.mock as um
    meta = {"cid": 62, "total_elements": 1, "pages_read": 1, "order_ok": True, "undated": 0, "stopped": "isLast"}
    since = dt.datetime(2022, 1, 1)
    deep = ("[" * 200000 + "]" * 200000).encode("ascii")
    # ag-1: a too-deep HTTP body is a decode failure of that request, never a batch abort
    class Resp:
        def __init__(self, body): self.body = body
        def read(self): return self.body
        def __enter__(self): return self
        def __exit__(self, *a): return False
    o_op = H._OPENER
    H._OPENER = Opener(lambda req, timeout=30: Resp(deep))
    try:
        try:
            H.http_get("https://x.example/a", retries=2, sleep=lambda s_: None)
            kind = "returned"
        except OSError as e:
            kind = "OSError"
        except RecursionError:
            kind = "RecursionError"
    finally:
        H._OPENER = o_op
    check("981ag ag-1: a body nested past the decoder limit ends as OSError (ticker failure), not RecursionError", kind == "OSError", kind)
    base_get = fake([[item(1, "01-Mar-2023 09:00")]])
    real_get = H.http_get
    def get(url, **kw):
        if "query=BAD" in url:
            H._OPENER = Opener(lambda req, timeout=30: Resp(deep))
            try:
                return real_get(url, sleep=lambda s_: None)
            finally:
                H._OPENER = o_op
        return base_get(url)
    d = tempfile.mkdtemp()
    tbl = os.path.join(tempfile.mkdtemp(), "t.tsv")
    H.http_get = get
    try:
        with contextlib.redirect_stdout(io.StringIO()) as buf:
            rc = H.main(["--tickers", "BAD,POUL", "--out", d, "--pause", "0", "--table", tbl])
    finally:
        H.http_get = real_get
    check("981ag ag-1: a too-deep response fails only its ticker: exit 3, later ticker stored, table written",
          rc == 3 and "INCOMPLETE tickers (1): BAD" in buf.getvalue() and os.path.exists(os.path.join(d, "POUL.jsonl"))
          and os.path.exists(tbl), str((rc, buf.getvalue())))
    dj = tempfile.mkdtemp()
    lst = os.path.join(dj, "l.json")
    open(lst, "wb").write(b'{"rows": ' + deep + b'}')
    with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
        try:
            rcj = H.main(["--tickers-json", lst, "--out", os.path.join(dj, "o")])
        except SystemExit as e:
            rcj = "exit%s" % e.code
        except RecursionError:
            rcj = "RecursionError"
    check("981ag ag-1: a too-deep --tickers-json is a usage error (exit 2)", rcj == "exit2", str(rcj))
    # ag-2: lock release failures never stop the batch
    def get_two(url, **kw):
        r_ = base_get(url)
        if "search/global" in url:
            q_ = urllib_q(url)
            r_ = json.loads(json.dumps(r_).replace("POUL", q_))
        return r_
    def urllib_q(url):
        import urllib.parse as up
        return up.parse_qs(up.urlparse(url).query)["query"][0]
    d2 = tempfile.mkdtemp()
    tbl2 = os.path.join(tempfile.mkdtemp(), "t.tsv")
    real_remove = os.remove
    def rm(path, *a, **k):
        if str(path).endswith("POUL.lock.excl"):
            raise PermissionError(13, "denied", path)
        return real_remove(path, *a, **k)
    o_f = H.fcntl
    H.fcntl = None
    H.http_get = get_two
    try:
        with um.patch.object(os, "remove", rm), contextlib.redirect_stdout(io.StringIO()) as buf2:
            rc2 = H.main(["--tickers", "POUL,ADIB", "--out", d2, "--pause", "0", "--table", tbl2])
    finally:
        H.fcntl = o_f
        H.http_get = real_get
    out2 = buf2.getvalue()
    check("981ag ag-2: a lock-file removal failure after POUL's publication is logged with the lock path; ADIB runs, table written, exit 0",
          rc2 == 0 and "POUL.lock.excl" in out2 and "lock release warning" in out2
          and os.path.exists(os.path.join(d2, "ADIB.jsonl")) and os.path.exists(os.path.join(d2, "POUL.jsonl"))
          and os.path.exists(os.path.join(d2, "_state", "POUL.json")) and os.path.exists(tbl2), str((rc2, out2)))
    depth = []
    real_tl = H.ticker_lock
    @contextlib.contextmanager
    def bad_exit(out_dir, sym):
        depth.append(1)
        try:
            with real_tl(out_dir, sym):
                yield
        finally:
            depth.pop()
        if not depth:                 # only the outermost (main's) release fails
            raise OSError("unlock failed")
    d3 = tempfile.mkdtemp()
    H.http_get = get_two
    try:
        with um.patch.object(H, "ticker_lock", bad_exit), contextlib.redirect_stdout(io.StringIO()) as buf3:
            rc3 = H.main(["--tickers", "POUL,ADIB", "--out", d3, "--pause", "0"])
    finally:
        H.http_get = real_get
    check("981ag ag-2: a failed unlock at the ticker boundary is logged and the batch continues (both stored, exit 0)",
          rc3 == 0 and "lock cleanup failed" in buf3.getvalue() and os.path.exists(os.path.join(d3, "ADIB.jsonl")), str((rc3, buf3.getvalue())))
    # ag-3: an archive that disappears after the isfile check is missing, not zero
    d4 = tempfile.mkdtemp()
    H.store(d4, "POUL", {"1": H.to_row(item(1, "01-Mar-2023 09:00"))}, meta, since, H.BASE)
    real_isfile = os.path.isfile
    arch = os.path.join(d4, "POUL.jsonl")
    os.remove(arch)
    with um.patch.object(os.path, "isfile", lambda p_: True if p_ == arch else real_isfile(p_)):
        r4 = H.count_row(d4, "POUL", None, "2022-01-01", H.BASE)
    check("981ag ag-3: an archive missing at open time gives a reason-only row, no counts",
          "cid" not in r4 and "rows_since_2022" not in r4 and "disappeared" in str(r4.get("stop_reason")), str(r4))
    open(arch, "w").close()
    _marker_published_empty(d4, "POUL")
    r5 = H.count_row(d4, "POUL", None, "2022-01-01", H.BASE)
    check("981ag ag-3: an archive that opens and is zero bytes still reports zero", r5.get("rows_since_2022") == 0 and r5.get("cid") == 62, str(r5))

def test_981ah_findings():
    import contextlib, io, http.client, time, unittest.mock as um
    meta = {"cid": 62, "total_elements": 1, "pages_read": 1, "order_ok": True, "undated": 0, "stopped": "isLast"}
    since = dt.datetime(2022, 1, 1)
    # ah-4: protocol errors are retried, then fail the ticker (OSError), never escape
    calls = []
    def boom_factory(exc):
        def boom(req, timeout=30):
            calls.append(1)
            raise exc
        return boom
    o_op = H._OPENER
    try:
        for exc in (http.client.BadStatusLine("x"), http.client.RemoteDisconnected("gone")):
            del calls[:]
            H._OPENER = Opener(boom_factory(exc))
            try:
                H.http_get("https://x.example/a", retries=3, sleep=lambda n: None)
                got = None
            except OSError as e:
                got = e
            check("981ah ah-4: %s is retried 3 times then fails the request as OSError" % type(exc).__name__,
                  isinstance(got, OSError) and not isinstance(got, H.Fatal) and len(calls) == 3 and "giving up" in str(got), str((got, len(calls))))
        del calls[:]
        import urllib.error
        H._OPENER = Opener(boom_factory(urllib.error.HTTPError("https://x.example/a", 404, "nf", {}, None)))
        try:
            H.http_get("https://x.example/a", retries=3, sleep=lambda n: None)
            fat = False
        except H.Fatal:
            fat = True
        check("981ah ah-4: a 404 still stops the batch at once (Fatal, one call)", fat and len(calls) == 1, str(len(calls)))
    finally:
        H._OPENER = o_op
    # ah-1: recovery removes only an exact-token, still-stale file, and never renames
    d = tempfile.mkdtemp()
    lp = os.path.join(d, "_generation.lock.excl")
    def mk(pid_text, age):
        with open(lp, "w") as f:
            f.write(pid_text)
        t = time.time() - age
        os.utime(lp, (t, t))
    mk("999999999\n", 10)
    stale, tok = H._lock_is_stale(lp)
    with um.patch.object(H.os, "rename", side_effect=AssertionError("rename used")):
        r_ok = H._recover_stale_lock(lp, tok)
    check("981ah ah-1: a dead-owner lock with the judged token is removed without any rename", stale and r_ok is True and not os.path.exists(lp), str((stale, r_ok)))
    mk("999999999\n", 10)
    stale, tok = H._lock_is_stale(lp)
    with open(lp, "w") as f:
        f.write("%d\n" % os.getpid())     # a live run replaced it after the judgement
    r_live = H._recover_stale_lock(lp, tok)
    check("981ah ah-1: a lock replaced after the judgement (token differs) is left in place intact",
          r_live is False and open(lp).read() == "%d\n" % os.getpid(), str(r_live))
    mk("999999999\n", 10)
    stale, tok = H._lock_is_stale(lp)
    with open(lp, "w") as f:
        f.write("999999998\n")     # replaced by ANOTHER stale-looking lock: the token differs, so it is not the one judged
    t_ = time.time() - 10
    os.utime(lp, (t_, t_))
    check("981ah ah-1: a different lock that also looks stale is not removed on the old token (exact match only)",
          H._lock_is_stale(lp)[0] and H._recover_stale_lock(lp, tok) is False and os.path.exists(lp))
    mk("%d\n" % os.getpid(), 10)
    tok_live = (os.stat(lp).st_mtime_ns, open(lp, "rb").read(64))
    check("981ah ah-1: a live owner with an exact token match is still not removed", H._recover_stale_lock(lp, tok_live) is False and os.path.exists(lp))
    mk("999999999\n", 10)
    stale, tok = H._lock_is_stale(lp)
    with um.patch.object(H.os, "remove", side_effect=PermissionError("no")):
        r_fail = H._recover_stale_lock(lp, tok)
    check("981ah ah-1: a removal that fails reports no progress (False) and the file stands", r_fail is False and os.path.exists(lp), str(r_fail))
    os.remove(lp)
    check("981ah ah-1: an absent lock counts as gone (True)", H._recover_stale_lock(lp, (1, b"x")) is True)
    # ah-3: no progress from recovery still ends at the deadline
    sd = tempfile.mkdtemp()
    mk2 = os.path.join(sd, "_generation.lock.excl")
    with open(mk2, "w") as f:
        f.write("999999999\n")
    t0 = time.monotonic()
    with um.patch.object(H, "fcntl", None), um.patch.object(H, "LOCK_WAIT_S", 0.3), \
            um.patch.object(H, "_recover_stale_lock", lambda lp_, tk: False):
        try:
            H._acquire_generation_lock(sd)
            got3 = None
        except OSError as e:
            got3 = e
    check("981ah ah-3: an unrecoverable stale lock ends in OSError at the deadline, not a spin",
          isinstance(got3, OSError) and 0.25 <= time.monotonic() - t0 < 5, str((got3, time.monotonic() - t0)))
    with um.patch.object(H, "fcntl", None):
        rel = H._acquire_generation_lock(sd)
    check("981ah ah-3: when recovery removes the stale entry the lock is taken at once", callable(rel) and os.path.exists(mk2))
    rel()
    # ah-2: Windows probe cannot signal; fake kernel32
    import ctypes
    class K32:
        def __init__(s, handle=1, err=0, ok=True, code=259):
            s.handle, s.err, s.ok, s.code, s.closed, s.rights = handle, err, ok, code, 0, None
        def OpenProcess(s, rights, inherit, pid):
            s.rights = rights
            return s.handle
        def GetLastError(s): return s.err
        def GetExitCodeProcess(s, h, ref):
            ref._obj.value = s.code
            return s.ok
        def CloseHandle(s, h):
            s.closed += 1
            return 1
    k = K32()
    check("981ah ah-2: STILL_ACTIVE means alive, with the query-only right, handle closed",
          H._pid_alive_windows(5, k) is True and k.rights == 0x1000 and k.closed == 1)
    check("981ah ah-2: a process that exited with a non-zero code is dead (only 259 is alive)",
          H._pid_alive_windows(5, K32(code=1)) is False)
    k = K32(code=0)
    check("981ah ah-2: an exited process is dead", H._pid_alive_windows(5, k) is False and k.closed == 1)
    check("981ah ah-2: no such pid (invalid parameter) is dead", H._pid_alive_windows(5, K32(handle=0, err=87)) is False)
    check("981ah ah-2: access denied is unknown (None), never dead", H._pid_alive_windows(5, K32(handle=0, err=5)) is None)
    k = K32(ok=False)
    check("981ah ah-2: a failed exit-code query is unknown and still closes the handle", H._pid_alive_windows(5, k) is None and k.closed == 1)
    class Bad:
        def OpenProcess(self, *a): raise RuntimeError("x")
    check("981ah ah-2: any probe failure is unknown", H._pid_alive_windows(5, Bad()) is None)
    with um.patch.object(H.os, "name", "nt"), um.patch.object(H.os, "kill", side_effect=AssertionError("os.kill used")), \
            um.patch.object(H, "_pid_alive_windows", lambda pid, k32=None: True):
        wa = H._pid_alive(4242)
    check("981ah ah-2: on Windows _pid_alive uses the probe and never os.kill", wa is True)
    # ah-5: the output directory's parent is synced on a retry, even when the directory exists
    base = tempfile.mkdtemp()
    out = os.path.join(base, "ann2")
    synced = []
    state = {"fail": True}
    def fake_sync(path):
        synced.append(path)
        if state["fail"] and path == os.path.abspath(base):
            raise OSError("sync failed")
    with um.patch.object(H, "_sync_directory", fake_sync):
        try:
            H._makedirs_synced(out)
            first = None
        except OSError as e:
            first = e
        del synced[:]
        state["fail"] = False
        H._makedirs_synced(out)
    check("981ah ah-5: the first call fails on the parent sync, the retry (directory exists) syncs the parent",
          isinstance(first, OSError) and os.path.abspath(base) in synced, str((first, synced)))
    sy2 = []
    with um.patch.object(H, "_sync_directory", sy2.append):
        H._makedirs_synced(os.path.join(base, "n1", "n2"))
    check("981ah ah-5: a fresh nested creation syncs each new directory's parent once, no duplicates",
          sorted(sy2) == sorted(set(sy2)) and os.path.abspath(base) in sy2 and os.path.join(os.path.abspath(base), "n1") in sy2, str(sy2))
    # ah-6: the final check re-reads the marker after the archive check
    d6 = tempfile.mkdtemp()
    H.store(d6, "POUL", {"1": H.to_row(item(1, "01-Mar-2023 09:00"))}, meta, since, H.BASE)
    arch = os.path.join(d6, "POUL.jsonl")
    sp = os.path.join(d6, "_state", "POUL.json")
    real_isfile = os.path.isfile
    def republish(pth):
        r_ = real_isfile(pth)
        if pth == arch:
            st_ = json.load(open(sp))
            st_["since"] = "2023-01-01"
            json.dump(st_, open(sp, "w"))
        return r_
    def run6(patch_isfile):
        o_sd = H._skip_decision
        H._skip_decision = lambda a_, sym, sp_: True
        try:
            ctx = um.patch.object(os.path, "isfile", republish) if patch_isfile else contextlib.nullcontext()
            with ctx, contextlib.redirect_stdout(io.StringIO()) as b:
                rc_ = H.main(["--tickers", "POUL", "--out", d6, "--pause", "0", "--since", "2022-01-01", "--base", H.BASE])
        finally:
            H._skip_decision = o_sd
        return rc_, b.getvalue()
    rc_ok, _o = run6(False)
    check("981ah ah-6: an unchanged publication still completes (rc 0)", rc_ok == 0, str((rc_ok, _o[-200:])))
    rc_chg, o_chg = run6(True)
    check("981ah ah-6: a marker republished for another cutoff after the archive check makes the ticker incomplete (rc 3)",
          rc_chg == 3 and "no longer matches" in o_chg, str((rc_chg, o_chg[-300:])))



def _marker_published_empty(d, sym):
    """981aj aj-2 fixture update: an emptied archive is a legitimately empty publication only when the
    marker records rows=0 (a marker recording rows>0 over an empty file is a damaged archive)."""
    sp = os.path.join(d, "_state", sym + ".json")
    st = json.load(open(sp))
    st["rows"] = 0
    json.dump(st, open(sp, "w"))


_FAKE_MSVCRT_981AK = """
import fcntl
LK_NBLCK, LK_UNLCK = 2, 0
def locking(fd, mode, n):
    if mode == LK_NBLCK:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    else:
        fcntl.flock(fd, fcntl.LOCK_UN)
"""


def test_981ak_windows_lock():
    """981ak ak-2: with fcntl absent and msvcrt present the per-ticker lock is an OS-released byte
    lock. A fake msvcrt backed by the real flock stands in (not a real Windows run). A SIGKILLed
    holder leaves the lock file; a rerun locks it without deleting anything."""
    import subprocess
    import types
    import unittest.mock as um
    d = tempfile.mkdtemp()
    _MADE.append(d)
    fake = types.ModuleType("fake_msvcrt")
    exec(_FAKE_MSVCRT_981AK, fake.__dict__)
    lock = os.path.join(d, "_state", "POUL.lock")
    ready = os.path.join(d, "ready")
    child = (
        "import sys, time, types\n"
        "sys.path.insert(0, %r)\n"
        "import harvest_mubasher_announcements as H\n"
        "fake = types.ModuleType('f'); exec(%r, fake.__dict__)\n"
        "H.fcntl = None; H.msvcrt = fake\n"
        "with H.ticker_lock(%r, 'POUL'):\n"
        "    open(%r, 'w').close()\n"
        "    time.sleep(60)\n" % (os.path.dirname(os.path.abspath(__file__)), _FAKE_MSVCRT_981AK, d, ready))
    proc = subprocess.Popen([sys.executable, "-c", child])
    try:
        t0 = __import__("time").monotonic()
        while not os.path.exists(ready) and __import__("time").monotonic() - t0 < 20:
            __import__("time").sleep(0.05)
        check("981ak ak-2: the child holds the lock", os.path.exists(ready) and os.path.exists(lock))
        with um.patch.object(H, "fcntl", None), um.patch.object(H, "msvcrt", fake), um.patch.object(H, "LOCK_WAIT_S", 0.3):
            try:
                with H.ticker_lock(d, "POUL"):
                    got = True
            except OSError as e:
                got = False
                msg = str(e)
        check("981ak ak-2: a live holder excludes (OSError after the wait)", got is False and "holds the publication lock" in msg)
        proc.kill()
        proc.wait()
        check("981ak ak-2: the crashed holder left its lock file", os.path.exists(lock))
        with um.patch.object(H, "fcntl", None), um.patch.object(H, "msvcrt", fake), um.patch.object(H, "LOCK_WAIT_S", 5):
            try:
                with H.ticker_lock(d, "POUL"):
                    got2 = True
                    inner = os.path.exists(lock)
            except OSError:
                got2, inner = False, False
        check("981ak ak-2: a rerun takes the lock after the crash with nothing deleted by hand", got2 and inner)
        check("981ak ak-2: the lock file is not removed on release and no .lock.excl is used",
              os.path.exists(lock) and not os.path.exists(lock + ".excl"))
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    # the README documents both the OS-released locks and the manual removal of the fallback file
    rd = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "docs", "disclosure_harvest", "README.md"), encoding="utf-8").read()
    check("981ak ak-2: README documents msvcrt locking and the manual .lock.excl removal",
          "981ak ak-2" in rd and "msvcrt" in rd and "delete" in rd and ".lock.excl" in rd)


def test_981ak_findings():
    """981ak ak-3 (the archive must be opened), ak-4 (rejected line, marker without a row count),
    ak-5 (drive-qualified tickers). Fixed synthetic archives."""
    import contextlib
    import io
    import unittest.mock as um
    meta = {"symbol": "POUL", "cid": 62, "pages_read": 1, "total_elements": 1, "order_ok": True,
            "undated": 0, "stopped": "isLast"}

    def build(n):
        d = tempfile.mkdtemp()
        _MADE.append(d)
        H.store(d, "POUL", {str(i): H.to_row(item(i, "15-Jun-2022 09:00")) for i in range(1, n + 1)},
                meta, dt.datetime(2022, 1, 1))
        return d

    def drop_rows_key(d):
        sp = os.path.join(d, "_state", "POUL.json")
        st = json.load(open(sp))
        st.pop("rows", None)
        json.dump(st, open(sp, "w"))
    # ak-3: an empty archive on disk whose exists() read False at load time (moved away, restored
    # before the later recheck) is still OPENED by the count path; the open is the evidence
    d = build(1)
    arch = os.path.join(d, "POUL.jsonl")
    open(arch, "w").close()
    _marker_published_empty(d, "POUL")
    opened = []
    real_exists = os.path.exists
    def spy_open(path, *a, **k):
        if str(path) == arch:
            opened.append(1)
        return open(path, *a, **k)
    H.open = spy_open
    try:
        with um.patch.object(os.path, "exists", lambda p_: False if p_ == arch else real_exists(p_)):
            r = H.count_row(d, "POUL")
    finally:
        del H.open
    check("981ak ak-3: the count path opens the archive even when an exists() check reads False",
          opened == [1], str(opened))
    check("981ak ak-3: a successfully opened zero-byte archive still reports zero", r.get("rows_since_2022") == 0 and r.get("cid") == 62, str(r))
    check("981ak ak-3: the merge path keeps the optional-file behaviour (a missing archive loads empty)",
          H.load_existing(os.path.join(d, "none.jsonl")) == {})
    try:
        H.load_existing(os.path.join(d, "none.jsonl"), None, require=True)
        raised = False
    except FileNotFoundError:
        raised = True
    check("981ak ak-3: require=True raises on a missing archive", raised)
    # ak-4: marker with no integer row count + a rejected line (the only line) -> reason-only
    d = build(1)
    drop_rows_key(d)
    open(os.path.join(d, "POUL.jsonl"), "w", encoding="utf-8").write("{not json\n")
    r = H.count_row(d, "POUL")
    check("981ak ak-4: no marker row count and a rejected line -> a reason-only row, no zeros, no cid",
          "cid" not in r and "rows_since_2022" not in r and "marker records no row count" in r.get("stop_reason", "")
          and "rejected lines=1" in r["stop_reason"], str(r))
    d = build(1)
    drop_rows_key(d)
    r = H.count_row(d, "POUL")
    check("981ak ak-4: no marker row count and a clean one-row archive keeps its counts", r.get("rows_since_2022") == 1 and r.get("cid") == 62, str(r))
    d = build(1)
    drop_rows_key(d)
    open(os.path.join(d, "POUL.jsonl"), "w").close()
    r = H.count_row(d, "POUL")
    check("981ak ak-4: no marker row count and a clean empty archive keeps numeric zeros", r.get("rows_since_2022") == 0 and r.get("cid") == 62, str(r))
    d = build(1)
    sp = os.path.join(d, "_state", "POUL.json")
    st = json.load(open(sp))
    st["rows"] = True  # a bool is not a row count even though True == 1
    json.dump(st, open(sp, "w"))
    open(os.path.join(d, "POUL.jsonl"), "a", encoding="utf-8").write("{not json\n")
    r = H.count_row(d, "POUL")
    check("981ak ak-4: a boolean marker rows value is not a row count (reason-only row)",
          "cid" not in r and "marker records no row count" in r.get("stop_reason", ""), str(r))
    d = build(1)
    r = H.count_row(d, "POUL")
    check("981ak ak-4: an integer marker row count that matches is unaffected", r.get("rows_since_2022") == 1, str(r))
    # ak-5: drive-qualified tickers are refused before anything is created; FAITA stays valid
    for bad in ("C:FAITA", "D:X", "c:abc"):
        out = tempfile.mkdtemp()
        _MADE.append(out)
        o_ht = H.harvest_ticker
        called = []
        H.harvest_ticker = lambda sym, *a_, **k_: called.append(sym) or ([], {"cid": None})
        try:
            with contextlib.redirect_stderr(io.StringIO()) as err:
                try:
                    H.main(["--tickers", bad, "--out", out, "--pause", "0"])
                    code = None
                except SystemExit as e:
                    code = e.code
        finally:
            H.harvest_ticker = o_ht
        check("981ak ak-5: %r is refused (exit 2), nothing fetched, no lock or state created" % bad,
              code == 2 and called == [] and os.listdir(out) == [] and "drive-qualified" in err.getvalue(), str((code, called, os.listdir(out))))
    out = tempfile.mkdtemp()
    _MADE.append(out)
    H.harvest_ticker = lambda sym, *a_, **k_: called.append(sym) or ([], {"cid": None})
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            H.main(["--tickers", "FAITA,FAIT", "--out", out, "--pause", "0"])
    finally:
        H.harvest_ticker = o_ht
    check("981ak ak-5: FAITA and FAIT stay valid", called[-2:] == ["FAITA", "FAIT"], str(called))


def test_981aj_findings():
    """981aj aj-2: a completed marker's recorded row count must be substantiated by the decoded archive."""
    meta = {"symbol": "POUL", "cid": 62, "pages_read": 1, "total_elements": 1, "order_ok": True,
            "undated": 0, "stopped": "isLast"}

    def build(n):
        d = tempfile.mkdtemp()
        _MADE.append(d)
        H.store(d, "POUL", {str(i): H.to_row(item(i, "15-Jun-2022 09:00")) for i in range(1, n + 1)},
                meta, dt.datetime(2022, 1, 1))
        return d
    d = build(1)
    st = json.load(open(os.path.join(d, "_state", "POUL.json")))
    ok = H.count_row(d, "POUL")
    check("981aj aj-2: an intact one-row archive keeps its counts (marker rows %s)" % st.get("rows"),
          st.get("rows") == 1 and ok.get("cid") == 62 and ok.get("rows_since_2022") == 1, str(ok))
    open(os.path.join(d, "POUL.jsonl"), "w", encoding="utf-8").write("{not json\n")
    r = H.count_row(d, "POUL")
    check("981aj aj-2: the only line is damaged -> a reason-only row, no zero counts, no cid",
          "cid" not in r and "rows_since_2022" not in r and "does not match the marker" in r.get("stop_reason", "")
          and "marker rows=1, decoded rows=0, rejected lines=1" in r["stop_reason"], str(r))
    d2 = build(2)
    lines = open(os.path.join(d2, "POUL.jsonl"), encoding="utf-8").read().splitlines()
    open(os.path.join(d2, "POUL.jsonl"), "w", encoding="utf-8").write(lines[0] + "\nbroken\n")
    r2 = H.count_row(d2, "POUL")
    check("981aj aj-2: one of two rows damaged -> reason-only (short counts are not reported either)",
          "cid" not in r2 and "marker rows=2, decoded rows=1" in r2.get("stop_reason", ""), str(r2))
    d4 = build(1)
    extra = json.dumps(H.to_row(item(9, "16-Jun-2022 09:00"))) + "\n"
    open(os.path.join(d4, "POUL.jsonl"), "a", encoding="utf-8").write(extra)
    r4 = H.count_row(d4, "POUL")
    check("981aj aj-2: more decoded rows than the marker records is not substantiated either",
          "cid" not in r4 and "marker rows=1, decoded rows=2" in r4.get("stop_reason", ""), str(r4))
    d3 = build(1)
    sp = os.path.join(d3, "_state", "POUL.json")
    st3 = json.load(open(sp))
    st3["rows"] = 0
    json.dump(st3, open(sp, "w"))
    open(os.path.join(d3, "POUL.jsonl"), "w", encoding="utf-8").write("")
    r3 = H.count_row(d3, "POUL")
    check("981aj aj-2: an archive published empty (marker rows 0, file empty) keeps zero counts",
          r3.get("cid") == 62 and r3.get("rows_since_2022") == 0, str(r3))


def main():
    import unittest.mock as _um
    # 981u u-1: the tracking patch lives only while the suite runs; importing
    # this module leaves tempfile.mkdtemp untouched.
    with _um.patch.object(tempfile, "mkdtemp", _tracked_mkdtemp):
        _guard(test_parse_and_text)
        _guard(test_981ag_findings)   # 981ah ah-9: inside the tracking scope, so its dirs are removed
        _guard(test_981ah_findings)
        _guard(test_981ae_ae1_directory_fsync_platform_aware)
        _guard(test_981ae_ae2_generation_lock_without_fcntl)
        _guard(test_981ae_ae3_recursion_markers)
        _guard(test_981ae_ae3_skip_paths)
        _guard(test_981ae_ae4_earliest_legacy_cutoff)
        _guard(test_981ae_ae5_report_base)
        _guard(test_981ae_ae6_other_drive)
        _guard(test_981ae_ae7_readme_mktemp_guarded)
        _guard(test_981ad_lock_fallback_and_marker_scan)
        _guard(test_harvest)
        _guard(test_store)
        _guard(test_table)
        _guard(test_http_guard)
        _guard(test_981_fixes)
        _guard(test_981g_fixes)
        _guard(test_981b_state_before_archive)
        _guard(test_981c_order_and_failure)
        _guard(test_981d_store_failure_continues)
        _guard(test_981e_state_read_and_truncated_body)
        _guard(test_981f_malformed_payloads)
        _guard(test_981h_fixes)
        _guard(test_981i_fixes)
        _guard(test_981j_fixes)
        _guard(test_981k_fixes)
        _guard(test_981l_fixes)
        _guard(test_981m_findings)
        _guard(test_981n_findings)
        _guard(test_981o_null_base)
        _guard(test_981p_findings)
        _guard(test_981q_findings)
        _guard(test_981r_findings)
        _guard(test_981s_findings)
        _guard(test_981t_findings)
        _guard(test_981v_findings)
        _guard(test_981x_findings)
        _guard(test_981y_findings)
        _guard(test_981z_findings)
        _guard(test_981aa_findings)
        _guard(test_981ac_findings)
        _guard(test_981ab_findings)
        _guard(test_981af_findings)
        _guard(test_981aj_findings)
        _guard(test_981ak_findings)
        _guard(test_981ak_windows_lock)
        _guard(test_981u_import_leaves_tempfile)
        left = [d for d in _MADE if os.path.exists(d)]
        check("981p-7: no temporary directory is left after the suite", not left, str(left[:3]))
        print("test_harvest_mubasher_announcements: %d passed, %d failed" % (PASSED, FAILED))
        return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
