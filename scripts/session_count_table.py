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
                items += 1
                sd = DC.session_date(rec.get("date"))
                if sd is None:
                    continue
                parsed += 1
                rid = str(rec.get("id") or "")
                if rid and rid in ids:
                    continue
                ids.add(rid)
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


def write_tsv(path, cols, rows):
    with open(path, "w", encoding="utf-8") as f:
        f.write("\t".join(cols) + "\n")
        for r in rows:
            f.write("\t".join(str(r[c]) for c in cols) + "\n")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("directory")
    ap.add_argument("--summary", required=True)
    ap.add_argument("--sessions", required=True)
    a = ap.parse_args(argv)
    # 981s s-7: the same destination for both outputs would let the second
    # write silently replace the first and still report success.
    if os.path.realpath(a.summary) == os.path.realpath(a.sessions):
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
    summary, sessions = summarise(a.directory)
    write_tsv(a.summary, COLS, summary)
    write_tsv(a.sessions, ["ticker", "session", "n"], sessions)
    print("tickers=%d items=%d assigned=%d sessions_rows=%d" % (
        len(summary), sum(r["items"] for r in summary),
        sum(r["assigned"] for r in summary), len(sessions)))


if __name__ == "__main__":
    main()
