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


def test_981ak_case_only_alias():
    """981ak ak-6: nonexistent outputs that differ only by case are one destination on Windows.
    normcase is a no-op on POSIX, so the Windows fold is injected (ntpath.normcase)."""
    import ntpath
    import contextlib
    import io
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, "_state"))
        with open(os.path.join(d, "AAA.jsonl"), "w") as f:
            f.write(json.dumps({"id": "1", "date": "10-Nov-2026 09:00"}) + "\n")
        a, b = os.path.join(d, "report.tsv"), os.path.join(d, "REPORT.TSV")
        o_nc = os.path.normcase
        os.path.normcase = ntpath.normcase
        try:
            with contextlib.redirect_stderr(io.StringIO()):
                try:
                    S.main([d, "--summary", a, "--sessions", b])
                    code = None
                except SystemExit as e:
                    code = e.code
        finally:
            os.path.normcase = o_nc
        check("981ak ak-6: nonexistent case-only alias outputs are rejected (exit 2) and nothing is written",
              code == 2 and not os.path.exists(a) and not os.path.exists(b), str((code, os.listdir(d))))
        c, e_ = os.path.join(d, "a.tsv"), os.path.join(d, "b.tsv")
        os.path.normcase = ntpath.normcase
        try:
            code2 = S.main([d, "--summary", c, "--sessions", e_])
        finally:
            os.path.normcase = o_nc
        check("981ak ak-6: distinct names still work under the Windows fold", code2 in (0, None) and os.path.exists(c) and os.path.exists(e_), str(code2))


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
        # 981aj aj-4: probe symlink creation (Windows needs a privilege); skip only the symlink checks.
        try:
            os.symlink(arc, sym)
            can_sym = True
        except (OSError, NotImplementedError, AttributeError):
            can_sym = False
            print("SKIP (no symlink support): 981v v-6 symlink alias")
        if can_sym:
            p = subprocess.run([sys.executable, sc, d, "--summary", sym, "--sessions", out], capture_output=True, text=True)
            check("981v v-6: a symlink alias of an archive is refused, archive intact",
                  p.returncode == 2 and open(arc).read() == line, p.stderr)
        hard = os.path.join(d, "hard.tsv")
        os.link(arc, hard)
        p = subprocess.run([sys.executable, sc, d, "--summary", out, "--sessions", hard], capture_output=True, text=True)
        check("981v v-6: a hard-link alias of an archive is refused, archive intact",
              p.returncode == 2 and open(arc).read() == line, p.stderr)
        os.remove(hard)
        if can_sym:
            os.remove(sym)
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


def test_981aa_findings():
    import subprocess
    sc = os.path.join(HERE, "session_count_table.py")
    line = json.dumps({"id": "1", "date": "10-Nov-2026 09:00"}) + "\n"
    # aa-5: non-object JSON lines are skipped before counting; the reports are written
    with tempfile.TemporaryDirectory() as d:
        with open(os.path.join(d, "AAA.jsonl"), "w") as f:
            f.write("[]\n3\n\"x\"\nnull\ntrue\n" + line)
        summary, _ = S.summarise(d)
        check("981aa aa-5: [] 3 \"x\" null true are skipped, items counts only the object", summary[0]["items"] == 1 and summary[0]["assigned"] == 1, str(summary))
        a, b = os.path.join(d, "a.tsv"), os.path.join(d, "b.tsv")
        p = subprocess.run([sys.executable, sc, d, "--summary", a, "--sessions", b], capture_output=True, text=True)
        check("981aa aa-5: the command exits 0 and writes both reports", p.returncode == 0 and os.path.exists(a) and os.path.exists(b), p.stderr)
    # aa-6 / aa-7: destinations in the harvest namespace are refused; nothing is created or changed
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, "_state"))
        marker = os.path.join(d, "_state", "POUL.json")
        with open(marker, "w") as f:
            f.write('{"since": "2022-01-01"}')
        with open(os.path.join(d, "AAA.jsonl"), "w") as f:
            f.write(line)
        ok = os.path.join(d, "reports", "r.tsv")
        os.makedirs(os.path.dirname(ok))
        other = os.path.join(d, "other.tsv")
        bad = {"state marker": marker,
               "new file in _state": os.path.join(d, "_state", "NEW.json"),
               "path below a state file": os.path.join(d, "_state", "ADIB.json", "r.tsv"),
               "the _state dir": os.path.join(d, "_state"),
               "new direct .jsonl": os.path.join(d, "NEW.jsonl"),
               "upper-case .JSONL": os.path.join(d, "NEW2.JSONL"),
               "below a .jsonl path": os.path.join(d, "NEW3.jsonl", "r.tsv")}
        for label, dest in bad.items():
            for flag in ("--summary", "--sessions"):
                args = [flag, dest, "--sessions" if flag == "--summary" else "--summary", other]
                p = subprocess.run([sys.executable, sc, d] + args, capture_output=True, text=True)
                check("981aa aa-6/7: %s via %s is refused (exit 2)" % (label, flag), p.returncode == 2, "%s %s" % (p.returncode, p.stderr))
        check("981aa aa-6: the marker is untouched, nothing was created", open(marker).read() == '{"since": "2022-01-01"}'
              and not os.path.exists(os.path.join(d, "NEW.jsonl")) and not os.path.exists(os.path.join(d, "_state", "NEW.json"))
              and not os.path.exists(os.path.join(d, "_state", "ADIB.json")) and not os.path.exists(other))
        alias = os.path.join(d, "alias.tsv")
        os.link(marker, alias)
        p = subprocess.run([sys.executable, sc, d, "--summary", alias, "--sessions", other], capture_output=True, text=True)
        check("981aa aa-6: a hard-link alias of a _state file is refused, marker intact",
              p.returncode == 2 and open(marker).read() == '{"since": "2022-01-01"}', p.stderr)
        os.remove(alias)
        p = subprocess.run([sys.executable, sc, d, "--summary", ok, "--sessions", other], capture_output=True, text=True)
        check("981aa aa-6/7: ordinary .tsv paths (reports/r.tsv, other.tsv) stay valid", p.returncode == 0 and os.path.exists(ok) and os.path.exists(other), p.stderr)
    # aa-8: staged write; a failure leaves the old report whole and no temporary file behind
    with tempfile.TemporaryDirectory() as d:
        out = os.path.join(d, "o.tsv")
        with open(out, "w") as f:
            f.write("OLD\n")
        import unittest.mock as um
        with um.patch.object(S.os, "replace", side_effect=OSError("disk")):
            try:
                S.write_tsv(out, ["a"], [{"a": 1}])
                raised = False
            except OSError:
                raised = True
        check("981aa aa-8: a failed replace raises, the old report is intact, no .tmp left",
              raised and open(out).read() == "OLD\n" and os.listdir(d) == ["o.tsv"], str(os.listdir(d)))
        seen = []
        real = S.os.replace
        def spy(src, dst):
            seen.append((open(src).read(), open(dst).read()))
            return real(src, dst)
        with um.patch.object(S.os, "replace", spy):
            S.write_tsv(out, ["a"], [{"a": 1}])
        check("981aa aa-8: the new text is complete in the staging file before the swap, old file still whole then",
              seen == [("a\n1\n", "OLD\n")] and open(out).read() == "a\n1\n" and os.listdir(d) == ["o.tsv"], str(seen))
    # aa-9: cell escaping; plain names and numbers unchanged
    # 981aj aj-5: the tab and backslash FILENAME fixtures need a platform that accepts those names
    # (Windows rejects both); the escaping itself is checked on every platform through a synthetic row.
    with tempfile.TemporaryDirectory() as d:
        o = os.path.join(d, "syn.tsv")
        S.write_tsv(o, ["ticker", "n"], [{"ticker": "A\tB", "n": 1}, {"ticker": "C\\D", "n": 2}])
        ls = open(o).read().splitlines()
        check("981aj aj-5: a synthetic row with a tab and a backslash stays 2 columns, escaped (every platform)",
              ls == ["ticker\tn", "A\\tB\t1", "C\\\\D\t2"], str(ls))
    names_ok = True
    with tempfile.TemporaryDirectory() as d:
        try:
            with open(os.path.join(d, "A\tB.jsonl"), "w") as f:
                f.write(line)
            with open(os.path.join(d, "C\\D.jsonl"), "w") as f:
                f.write(line)
        except OSError:
            names_ok = False
            print("SKIP (platform rejects tab/backslash file names): 981aa aa-9 filename checks")
        if names_ok:
            a, b = os.path.join(d, "a.tsv"), os.path.join(d, "b.tsv")
            summary, sessions = S.summarise(d)
            S.write_tsv(a, S.COLS, summary)
            S.write_tsv(b, ["ticker", "session", "n"], sessions)
            for path, ncol in ((a, len(S.COLS)), (b, 3)):
                ls = open(path).read().splitlines()
                check("981aa aa-9: %s keeps every row at %d columns" % (os.path.basename(path), ncol),
                      all(len(l.split("\t")) == ncol for l in ls) and len(ls) == 3, str(ls))
            check("981aa aa-9: the tab and backslash are escaped", "A\\tB" in open(a).read() and "C\\\\D" in open(a).read())
    with tempfile.TemporaryDirectory() as d:
        o = os.path.join(d, "h.tsv")
        S.write_tsv(o, ["a\tb"], [{"a\tb": 1}])
        check("981aa aa-9: a header cell is escaped like a value", open(o).read() == "a\\tb\n1\n", repr(open(o).read()))
    check("981aa aa-9: tsv_cell leaves plain values and None alone, escapes CR/LF",
          S.tsv_cell("AAA") == "AAA" and S.tsv_cell(12) == "12" and S.tsv_cell(None) == "" and S.tsv_cell("a\r\nb") == "a\\r\\nb")


def test_981ag_missing_ids_not_distinct():
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, "_state"))
        with open(os.path.join(d, "NOID.jsonl"), "w") as f:
            for r in ({"date": "10-Nov-2026 09:00"}, {"id": "", "date": "10-Nov-2026 10:00"},
                      {"id": None, "date": "10-Nov-2026 11:00"}):
                f.write(json.dumps(r) + "\n")
        with open(os.path.join(d, "MIX.jsonl"), "w") as f:
            for r in ({"date": "10-Nov-2026 09:00"}, {"date": "10-Nov-2026 10:00"},
                      {"id": "7", "date": "10-Nov-2026 11:00"}, {"id": "7", "date": "10-Nov-2026 12:00"}):
                f.write(json.dumps(r) + "\n")
        summary, _ = S.summarise(d)
        by = {r["ticker"]: r for r in summary}
        check("981ag ag-4: three rows with no id are all assigned and none is a distinct id",
              by["NOID"]["assigned"] == 3 and by["NOID"]["distinct_ids"] == 0, str(by["NOID"]))
        check("981ag ag-4: id-less rows count, one identified id dedups: assigned 3, distinct 1",
              by["MIX"]["assigned"] == 3 and by["MIX"]["distinct_ids"] == 1, str(by["MIX"]))


def test_981aj_other_drive():
    """981aj aj-3: relpath raises ValueError across Windows drives; that path is outside the archive
    namespace and the earlier checks still apply."""
    import unittest.mock as um
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, "_state"))
        real = os.path.relpath

        def drive_relpath(a, b=os.curdir):
            raise ValueError("path is on mount 'D:', start on mount 'C:'")
        with um.patch.object(S.os.path, "relpath", drive_relpath):
            far = S.dest_conflict(d, os.path.join(tempfile.gettempdir(), "elsewhere", "r.tsv"))
            st = S.dest_conflict(d, os.path.join(d, "_state", "r.tsv"))
        check("981aj aj-3: a different-drive destination raises nothing and is not a conflict", far is None, str(far))
        check("981aj aj-3: the state-directory check still refuses it on the same path", st is not None
              and "state directory" in st, str(st))
        check("981aj aj-3: same-drive .jsonl-in-directory check unchanged",
              "ticker archive namespace" in (S.dest_conflict(d, os.path.join(d, "X.jsonl")) or ""))


def main():
    test_981aj_other_drive()
    test_981ag_missing_ids_not_distinct()
    test_981aa_findings()
    test_981y_hardlink_alias_between_reports()
    test_summarise()
    test_981r_out_of_range_session()
    test_981s_same_destination()
    test_981ak_case_only_alias()
    test_981v_report_destination_is_not_an_archive()
    print("test_session_count_table: %d passed, %d failed" % (CHECKS["pass"], CHECKS["fail"]))
    sys.exit(1 if CHECKS["fail"] else 0)


if __name__ == "__main__":
    main()
