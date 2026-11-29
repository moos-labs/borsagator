#!/usr/bin/env python3
"""Offline tests for scripts/session_count_table.py: fixed synthetic inputs."""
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
        check("duplicate id counted once, assigned 4", a["assigned"] == 4 and a["distinct_ids"] == 4, str(a))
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


def test_981r_out_of_range_session():
    import disclosure_counts as DC
    check("981r r-5: a stamp past the last date after the close is unparsed, no OverflowError",
          DC.session_date("31-Dec-9999 15:00") is None)
    with tempfile.TemporaryDirectory() as d:
        with open(os.path.join(d, "AAA.jsonl"), "w") as f:
            f.write(json.dumps({"id": "1", "date": "31-Dec-9999 15:00"}) + "\n")
            f.write(json.dumps({"id": "2", "date": "10-Nov-2026 09:00"}) + "\n")
        summary, _ = S.summarise(d)
        r = summary[0]
        check("981r r-5: the report runs; the stamp is counted unparsed, the other is parsed",
              r["items"] == 2 and r["parsed"] == 1 and r["unparsed"] == 1, str(r))
    check("981r r-5: normal session assignment is unchanged", DC.session_date("10-Nov-2026 15:00") == "2026-11-11")


def test_981s_same_destination():
    import subprocess
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, "_state"))
        with open(os.path.join(d, "AAA.jsonl"), "w") as f:
            f.write(json.dumps({"id": "1", "date": "10-Nov-2026 09:00"}) + "\n")
        same = os.path.join(d, "o.tsv")
        alias = os.path.join(d, ".", "o.tsv")
        sc = os.path.join(HERE, "session_count_table.py")
        p = subprocess.run([sys.executable, sc, d, "--summary", same, "--sessions", alias],
                           capture_output=True, text=True)
        check("981s s-7: the same destination is rejected and nothing is written",
              p.returncode != 0 and not os.path.exists(same), p.stderr)
        a, b = os.path.join(d, "a.tsv"), os.path.join(d, "b.tsv")
        p = subprocess.run([sys.executable, sc, d, "--summary", a, "--sessions", b],
                           capture_output=True, text=True)
        check("981s s-7: distinct destinations still work", p.returncode == 0 and os.path.exists(a) and os.path.exists(b), p.stderr)


def test_981v_report_destination_is_not_an_archive():
    import subprocess
    sc = os.path.join(HERE, "session_count_table.py")
    line = json.dumps({"id": "1", "date": "10-Nov-2026 09:00"}) + "\n"
    with tempfile.TemporaryDirectory() as d:
        arc = os.path.join(d, "AAA.jsonl")
        with open(arc, "w") as f:
            f.write(line)
        out = os.path.join(d, "o.tsv")
        for label, args in (("--summary", ["--summary", arc, "--sessions", out]),
                            ("--sessions", ["--summary", out, "--sessions", arc])):
            p = subprocess.run([sys.executable, sc, d] + args, capture_output=True, text=True)
            check("981v v-6: %s naming the scanned archive is refused (exit 2) and the archive is intact" % label,
                  p.returncode == 2 and open(arc).read() == line and not os.path.exists(out), p.stderr)
        sym = os.path.join(d, "sym.tsv")
        os.symlink(arc, sym)
        p = subprocess.run([sys.executable, sc, d, "--summary", sym, "--sessions", out], capture_output=True, text=True)
        check("981v v-6: a symlink alias of an archive is refused, archive intact",
              p.returncode == 2 and open(arc).read() == line, p.stderr)
        hard = os.path.join(d, "hard.tsv")
        os.link(arc, hard)
        p = subprocess.run([sys.executable, sc, d, "--summary", out, "--sessions", hard], capture_output=True, text=True)
        check("981v v-6: a hard-link alias of an archive is refused, archive intact",
              p.returncode == 2 and open(arc).read() == line, p.stderr)
        os.remove(hard); os.remove(sym)
        a, b = os.path.join(d, "a.tsv"), os.path.join(d, "b.tsv")
        p = subprocess.run([sys.executable, sc, d, "--summary", a, "--sessions", b], capture_output=True, text=True)
        check("981v v-6: distinct report destinations stay valid", p.returncode == 0 and os.path.exists(a) and os.path.exists(b), p.stderr)


def test_981y_hardlink_alias_between_reports():
    import subprocess
    sc = os.path.join(HERE, "session_count_table.py")
    with tempfile.TemporaryDirectory() as d:
        arcd = os.path.join(d, "arch"); os.makedirs(arcd)
        with open(os.path.join(arcd, "AAA.jsonl"), "w") as f:
            f.write(json.dumps({"id": "1", "date": "10-Nov-2026 09:00"}) + "\n")
        one, two = os.path.join(d, "one.tsv"), os.path.join(d, "two.tsv")
        with open(one, "w") as f:
            f.write("keep\n")
        os.link(one, two)
        p = subprocess.run([sys.executable, sc, arcd, "--summary", one, "--sessions", two], capture_output=True, text=True)
        check("981y y-6: two existing hard-linked report files are refused (exit 2) and left unwritten",
              p.returncode == 2 and open(one).read() == "keep\n", p.stderr)
        os.unlink(two)
        three = os.path.join(d, "three.tsv")
        with open(three, "w") as f:
            f.write("other\n")
        p = subprocess.run([sys.executable, sc, arcd, "--summary", one, "--sessions", three], capture_output=True, text=True)
        check("981y y-6: two distinct existing report files stay valid", p.returncode == 0 and open(one).read() != "keep\n", p.stderr)


def main():
    test_981y_hardlink_alias_between_reports()
    test_summarise()
    test_981r_out_of_range_session()
    test_981s_same_destination()
    test_981v_report_destination_is_not_an_archive()
    print("test_session_count_table: %d passed, %d failed" % (CHECKS["pass"], CHECKS["fail"]))
    sys.exit(1 if CHECKS["fail"] else 0)


if __name__ == "__main__":
    main()
