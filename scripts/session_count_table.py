#!/usr/bin/env python3
"""Per-ticker session-date counts from a Mubasher harvest directory
(INS-IMPROVE-173). Descriptive only, stdlib only. Uses the session rule in
scripts/disclosure_counts.py (Cairo-time reading, 14:30 close, Sun-Thu,
no holiday calendar; the rule is pending Moos's confirmation).

  python3 scripts/session_count_table.py DIR --summary OUT.tsv --sessions OUT2.tsv

summary columns: ticker, items, parsed, unparsed, distinct_ids, sessions_with_items,
first_session, last_session, max_items_in_a_session, assigned.
sessions columns: ticker, session, n (one row per ticker and session with n > 0).
Count semantics (981z z-4): `items` and `parsed` count INPUT ROWS (every JSON object line,
so two rows with the same id count twice in both); `assigned` and the sessions table count
DISTINCT ids (rows sharing an id within a ticker count once, as load_counts does; a row with no
id always counts). `unparsed` = items - parsed (rows whose stamp has no session date) and is
listed, never dropped silently. Non-object and malformed lines are not rows.
"""
import argparse
import json
import os
import sys
import tempfile

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import disclosure_counts as DC  # noqa: E402

COLS = ["ticker", "items", "parsed", "unparsed", "distinct_ids",
        "sessions_with_items", "first_session", "last_session",
        "max_items_in_a_session", "assigned"]


def summarise(directory):
    """(summary rows, session rows) for every DIR/<T>.jsonl, in file order."""
    summary, sessions = [], []
    for fn in sorted(os.listdir(directory)):
        if not fn.lower().endswith(".jsonl"):
            continue
        t = os.path.splitext(fn)[0].upper()
        items = parsed = 0
        ids, per = set(), {}
        with open(os.path.join(directory, fn), encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                # 981aa aa-5: a valid JSON line that is not an object ([] , 3, "x") is not a
                # record: skipped before it is counted, as the harvester's own loader does.
                if not isinstance(rec, dict):
                    continue
                items += 1
                sd = DC.session_date(rec.get("date"))
                if sd is None:
                    continue
                parsed += 1
                rid = str(rec.get("id") or "")
                if rid and rid in ids:
                    continue
                if rid:
                    ids.add(rid)    # 981ag ag-4: a row with no id counts as assigned but is not a distinct id
                per[sd] = per.get(sd, 0) + 1
        ss = sorted(per)
        summary.append({"ticker": t, "items": items, "parsed": parsed,
                        "unparsed": items - parsed, "distinct_ids": len(ids),
                        "sessions_with_items": len(per),
                        "first_session": ss[0] if ss else "",
                        "last_session": ss[-1] if ss else "",
                        "max_items_in_a_session": max(per.values()) if per else 0,
                        "assigned": sum(per.values())})
        sessions += [{"ticker": t, "session": s, "n": per[s]} for s in ss]
    return summary, sessions


def tsv_cell(v):
    """981aa aa-9: the harvest table's cell convention (scripts/harvest_mubasher_announcements.py
    tsv_cell): backslash, tab, newline and carriage return are escaped so no value (a ticker taken
    from a file name) can shift a column or split a row. Plain names and numbers are unchanged."""
    if v is None:
        return ""
    return (str(v).replace("\\", "\\\\").replace("\t", "\\t")
            .replace("\n", "\\n").replace("\r", "\\r"))


def write_tsv(path, cols, rows):
    """981aa aa-8: staged in a unique temporary file in the destination directory and swapped in
    with os.replace after the write succeeds, so a reader never sees a truncated report and a
    failed write leaves the old report in place."""
    text = "\t".join(tsv_cell(c) for c in cols) + "\n"
    for r in rows:
        text += "\t".join(tsv_cell(r[c]) for c in cols) + "\n"
    d = os.path.dirname(path) or "."
    fd, tmp = tempfile.mkstemp(dir=d, prefix=os.path.basename(path) + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def dest_conflict(directory, dest):
    """981aa aa-6/aa-7: a reason when the report destination would land in the harvest's own
    namespace, else None. aa-6: the resolved _state directory and anything below it (markers,
    source records, locks, the generation counter), plus existing aliases (hard links) of its
    files. aa-7: a .jsonl directly in the input directory (a new one would be scanned as an
    archive later), or anything below such a path."""
    rt = os.path.realpath(dest)
    rd = os.path.realpath(directory)
    rs = os.path.realpath(os.path.join(rd, "_state"))
    if rt == rs or rt.startswith(rs.rstrip(os.sep) + os.sep):
        return "inside the harvest state directory %s" % rs
    if os.path.exists(dest) and os.path.isdir(rs):
        for root, _dirs, files in os.walk(rs):
            for fn in files:
                try:
                    if os.path.samefile(dest, os.path.join(root, fn)):
                        return "an alias of the harvest state file %s" % os.path.join(root, fn)
                except OSError:
                    continue
    try:
        rel = os.path.relpath(rt, rd)
    except ValueError:
        # 981aj aj-3: another Windows drive has no relative path: outside the direct archive
        # namespace. The state and alias checks above have already run.
        rel = os.curdir
    if rel != os.curdir and rel != os.pardir and not rel.startswith(os.pardir + os.sep):
        if rel.split(os.sep)[0].lower().endswith(".jsonl"):
            return "a .jsonl path directly in the input directory (ticker archive namespace)"
    return None


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("directory")
    ap.add_argument("--summary", required=True)
    ap.add_argument("--sessions", required=True)
    a = ap.parse_args(argv)
    # 981s s-7: the same destination for both outputs would let the second
    # write silently replace the first and still report success.
    # 981ak ak-6: normcase folds the case on Windows (a no-op on POSIX), so nonexistent outputs that
    # differ only by case ("report.tsv" and "REPORT.TSV") are the same destination there; realpath
    # keeps the spelling of missing components, so it alone would let both through.
    if os.path.normcase(os.path.realpath(a.summary)) == os.path.normcase(os.path.realpath(a.sessions)):
        ap.error("--summary and --sessions name the same file: %s" % a.summary)
    # 981y y-6: two existing outputs that are hard links (or other aliases) of one file have
    # different canonical paths; samefile compares (device, inode). The realpath check above
    # stays for outputs that do not exist yet.
    if os.path.exists(a.summary) and os.path.exists(a.sessions) \
            and os.path.samefile(a.summary, a.sessions):
        ap.error("--summary and --sessions are the same file (an alias): %s, %s" % (a.summary, a.sessions))
    # 981v v-6: a report destination must not be a scanned archive. samefile
    # compares (device, inode), so symlink aliases and existing hard links of a
    # DIR/<T>.jsonl are refused as well as the path itself; the check runs before
    # either report is opened for writing.
    try:
        _archives = [os.path.join(a.directory, fn) for fn in sorted(os.listdir(a.directory))
                     if fn.lower().endswith(".jsonl")]
    except OSError:
        _archives = []
    for _flag, _dest in (("--summary", a.summary), ("--sessions", a.sessions)):
        if not os.path.exists(_dest):
            continue
        for _arc in _archives:
            if os.path.samefile(_dest, _arc):
                ap.error("%s %s is the scanned archive %s (or an alias of it); "
                         "choose a report path outside the archives" % (_flag, _dest, _arc))
    for _flag, _dest in (("--summary", a.summary), ("--sessions", a.sessions)):
        _why = dest_conflict(a.directory, _dest)
        if _why:
            ap.error("%s %s is %s; choose a report path outside the harvest data" % (_flag, _dest, _why))
    summary, sessions = summarise(a.directory)
    write_tsv(a.summary, COLS, summary)
    write_tsv(a.sessions, ["ticker", "session", "n"], sessions)
    print("tickers=%d items=%d assigned=%d sessions_rows=%d" % (
        len(summary), sum(r["items"] for r in summary),
        sum(r["assigned"] for r in summary), len(sessions)))


if __name__ == "__main__":
    main()
