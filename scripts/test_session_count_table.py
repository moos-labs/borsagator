#!/usr/bin/env python3
"""Offline tests for scripts/session_count_table.py: fixed synthetic inputs."""
import contextlib
import json
import os
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import session_count_table as S  # noqa: E402

CHECKS = {"pass": 0, "fail": 0}


def check(name, ok, detail=""):
    CHECKS["pass" if ok else "fail"] += 1
    if not ok:
        print("FAIL %s %s" % (name, detail))


def test_summarise():
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, "_state"))
        lines = [
            {"id": "1", "date": "10-Nov-2026 09:00"},   # Tue before close: 2026-11-10
            {"id": "2", "date": "10-Nov-2026 15:00"},   # Tue after close: Wed 2026-11-11
            {"id": "3", "date": "13-Nov-2026 09:00"},   # Fri: Sun 2026-11-15
            {"id": "3", "date": "13-Nov-2026 09:00"},   # duplicate id: counted once
            {"id": "4", "date": "garbage"},             # unparsed
            {"id": "5", "date": "10-Nov-2026 10:00"},   # second item on 2026-11-10
        ]
        with open(os.path.join(d, "AAA.jsonl"), "w") as f:
            for r in lines:
                f.write(json.dumps(r) + "\n")
            f.write("not json\n")
        with open(os.path.join(d, "BBB.jsonl"), "w") as f:
            f.write("")
        with open(os.path.join(d, "_state", "AAA.json"), "w") as f:
            f.write("{}")
        summary, sessions = S.summarise(d)
        a = summary[0]
        check("files in file order, only .jsonl", [r["ticker"] for r in summary] == ["AAA", "BBB"])
        check("items count json lines, bad json line skipped", a["items"] == 6, str(a))
        check("parsed and unparsed split", (a["parsed"], a["unparsed"]) == (5, 1), str(a))
        check("duplicate id counted once for assignment (4); distinct_ids counts all five ids, the unparsed one included", a["assigned"] == 4 and a["distinct_ids"] == 5, str(a))
        check("session dates follow the rule (before close, after close, Friday)",
              sessions == [{"ticker": "AAA", "session": "2026-11-10", "n": 2},
                           {"ticker": "AAA", "session": "2026-11-11", "n": 1},
                           {"ticker": "AAA", "session": "2026-11-15", "n": 1}], str(sessions))
        check("first, last, max per session", (a["first_session"], a["last_session"], a["max_items_in_a_session"])
              == ("2026-11-10", "2026-11-15", 2), str(a))
        b = summary[1]
        check("empty file is measured: zeros and blank dates", (b["items"], b["assigned"], b["first_session"], b["max_items_in_a_session"])
              == (0, 0, "", 0), str(b))
        out = os.path.join(d, "s.tsv")
        S.write_tsv(out, S.COLS, summary)
        ls = open(out).read().splitlines()
        check("tsv header and one row per ticker", ls[0].split("\t") == S.COLS and len(ls) == 3
              and ls[1].split("\t")[0] == "AAA")


def test_1005b_11_id_less_records():
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, "_state"))
        with open(os.path.join(d, "AAA.jsonl"), "w") as f:
            for r in ({"date": "10-Nov-2026 09:00"}, {"id": "", "date": "10-Nov-2026 09:30"},
                      {"id": "7", "date": "10-Nov-2026 10:00"}):
                f.write(json.dumps(r) + "\n")
        summary, sessions = S.summarise(d)
        a = summary[0]
        check("1005b-11: ID-less records add no id (distinct_ids 1, from the one real id)", a["distinct_ids"] == 1, str(a))
        check("1005b-11: both ID-less records and the real one still count in their session",
              a["assigned"] == 3 and sessions == [{"ticker": "AAA", "session": "2026-11-10", "n": 3}], str((a, sessions)))


def test_1005m_m2_non_object_lines():
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, "_state"))
        with open(os.path.join(d, "AAA.jsonl"), "w") as f:
            for ln in ("null", "[]", '"s"', "7", json.dumps({"id": "1", "date": "10-Nov-2026 09:00"})):
                f.write(ln + "\n")
        with open(os.path.join(d, "BBB.jsonl"), "w") as f:
            f.write(json.dumps({"id": "2", "date": "10-Nov-2026 09:00"}) + "\n")
        summary, sessions = S.summarise(d)
        a = {r["ticker"]: r for r in summary}
        check("1005m m-2: non-object lines are skipped, not counted as items", a["AAA"]["items"] == 1 and a["AAA"]["parsed"] == 1, str(a))
        check("1005m m-2: the other ticker is still summarised", a["BBB"]["items"] == 1 and len(sessions) == 2, str((a, sessions)))


def test_1006o_o13_o14():
    """1006o o-13: an interrupted publication is excluded; o-14: identical outputs are refused."""
    with tempfile.TemporaryDirectory() as d:      # 1006s F10: removed after the run
        os.makedirs(os.path.join(d, "_state"))
        with open(os.path.join(d, "POUL.jsonl"), "w") as f:
            f.write(json.dumps({"id": "1", "date": "10-Nov-2026 09:00"}) + "\n")
        summary, _ = S.summarise(d)
        check("1006o o-13: a completed publication is summarised", len(summary) == 1, str(summary))
        with open(os.path.join(d, "_state", "POUL.inprogress"), "w") as f:
            f.write("{}")
        summary, sessions = S.summarise(d)
        check("1006o o-13: a marked publication is excluded from the session tables",
              summary == [] and sessions == [], str(summary))
        out = os.path.join(d, "both.tsv")
        rc = S.main([d, "--summary", out, "--sessions", os.path.join(d, ".", "both.tsv")])
        check("1006o o-14: identical output paths are refused", rc == 2, "rc=%s" % rc)


def test_1006s_f1_markerless_incomplete_state():
    """1006s F1: a markerless store-pending / max_pages / unverified-empty state is excluded from the
    session tables, as the ledger reader excludes it; a completed state is still summarised."""
    for stop, expect_rows in (("store-pending", 0), ("max_pages", 0), ("unverified empty page", 0), ("isLast", 1)):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "_state"))
            with open(os.path.join(d, "POUL.jsonl"), "w") as f:
                f.write(json.dumps({"id": "1", "date": "10-Nov-2026 09:00"}) + "\n")
            with open(os.path.join(d, "_state", "POUL.json"), "w") as f:
                json.dump({"since": "2022-01-01", "stopped": stop}, f)
            summary, sessions = S.summarise(d)
            check("1006s F1: markerless state stopped=%r gives %d summary rows" % (stop, expect_rows),
                  len(summary) == expect_rows and len(sessions) == expect_rows, str(summary))


def test_1006p_b4_hardlink():
    with tempfile.TemporaryDirectory() as d:      # 1006s F10: removed after the run
        with open(os.path.join(d, "POUL.jsonl"), "w") as f:
            f.write(json.dumps({"id": "1", "date": "10-Nov-2026 09:00"}) + "\n")
        a, b = os.path.join(d, "a.tsv"), os.path.join(d, "b.tsv")
        open(a, "w").write("keep\n")
        os.link(a, b)
        rc = S.main([d, "--summary", a, "--sessions", b])
        check("1006p B4: hard-linked outputs are refused (samefile)", rc == 2, "rc=%s" % rc)
        check("1006p B4: the shared file is untouched", open(a).read() == "keep\n")
        x, y = os.path.join(d, "x.tsv"), os.path.join(d, "y.tsv")
        rc = S.main([d, "--summary", x, "--sessions", y])
        # 1006s F11: both reports must exist for distinct paths
        check("1006p B4: distinct outputs are still written (both reports)",
              rc in (0, None) and os.path.exists(x) and os.path.exists(y), "rc=%s" % rc)


def test_1006u_f10_publication_during_read():
    """1006u F10: a publication that starts while the JSONL is being read excludes the file."""
    with contextlib.ExitStack() as stack:
        _f10_body(stack)


def _f10_body(stack):
    def build():
        d = stack.enter_context(tempfile.TemporaryDirectory())   # 1006v F6: removed when the test ends
        os.makedirs(os.path.join(d, "_state"))
        with open(os.path.join(d, "AAA.jsonl"), "w") as f:
            f.write(json.dumps({"id": "1", "date": "10-Nov-2026 09:00"}) + "\n")
        with open(os.path.join(d, "_state", "AAA.json"), "w") as f:
            f.write("{}")
        return d
    d = build()
    orig = S.DC.session_date
    def hook(v):
        open(os.path.join(d, "_state", "AAA.inprogress"), "w").write("{}")   # store() sets the marker mid-read
        return orig(v)
    S.DC.session_date = hook
    try:
        summary, sessions = S.summarise(d)
    finally:
        S.DC.session_date = orig
    check("1006u F10: a publication starting mid-read gives the file excluded, not counted",
          summary == [] and sessions == [], str((summary, sessions)))
    d = build()
    summary, _ = S.summarise(d)
    check("1006u F10: control: with no publication the file is counted", len(summary) == 1 and summary[0]["assigned"] == 1, str(summary))
    d = build()
    def hook2(v):
        open(os.path.join(d, "_state", "AAA.json"), "w").write(json.dumps({"stopped": "store-pending"}))
        return orig(v)
    S.DC.session_date = hook2
    try:
        summary, _ = S.summarise(d)
    finally:
        S.DC.session_date = orig
    check("1006u F10: a state replaced by an unfinished one mid-read excludes the file", summary == [], str(summary))


def main():
    test_1006u_f10_publication_during_read()
    test_1006p_b4_hardlink()
    test_1006o_o13_o14()
    test_1006s_f1_markerless_incomplete_state()
    test_summarise()
    test_1005b_11_id_less_records()
    test_1005m_m2_non_object_lines()
    print("test_session_count_table: %d passed, %d failed" % (CHECKS["pass"], CHECKS["fail"]))
    sys.exit(1 if CHECKS["fail"] else 0)


if __name__ == "__main__":
    main()
