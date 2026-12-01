#!/usr/bin/env python3
"""Per-ticker session-date counts from a Mubasher harvest directory
(INS-IMPROVE-173). Descriptive only, stdlib only. Uses the session rule in
scripts/disclosure_counts.py (Cairo-time reading, 14:30 close, Sun-Thu,
no holiday calendar; the rule is pending Moos's confirmation).

  python3 scripts/session_count_table.py DIR --summary OUT.tsv --sessions OUT2.tsv

summary columns: ticker, items, parsed, unparsed, distinct_ids, sessions_with_items,
first_session, last_session, max_items_in_a_session, assigned.
sessions columns: ticker, session, n (one row per ticker and session with n > 0).
Items sharing an id within a ticker count once (as load_counts does); unparsed
stamps are listed in the summary count, never dropped silently.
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
        # 1006o o-13: a publication marker means an interrupted publication, which the ledger
        # reader (disclosure_counts.load_counts) excludes; the session tables exclude it too.
        if os.path.exists(os.path.join(directory, "_state",
                                       os.path.splitext(fn)[0] + ".inprogress")):
            continue
        # 1006s F1: a markerless unfinished state (store-pending, max_pages, unverified empty page)
        # is excluded as well, the same rule the ledger reader applies.
        if DC.state_is_incomplete(directory, os.path.splitext(fn)[0]):
            continue
        t = os.path.splitext(fn)[0].upper()
        items = parsed = 0
        ids, all_ids, per = set(), set(), {}
        _stem = os.path.splitext(fn)[0]
        _marker = os.path.join(directory, "_state", _stem + ".inprogress")
        _raw0 = DC._read_state_raw(directory, _stem)
        with open(os.path.join(directory, fn), encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(rec, dict):   # 1005m m-2: null, [], a string
                    continue
                items += 1
                if isinstance(rec, dict) and rec.get("id"):
                    all_ids.add(str(rec["id"]))   # 986b F6: distinct ids over every record, dated or not
                sd = DC.session_date(rec.get("date"))
                if sd is None:
                    continue
                parsed += 1
                rid = str(rec.get("id") or "")
                if rid and rid in ids:
                    continue
                if rid:
                    ids.add(rid)   # 1005b-11: an ID-less record is not an id
                per[sd] = per.get(sd, 0) + 1
        # 1006u F10: a publication that started while the JSONL was being read (marker set, state removed or
        # replaced, or an unfinished state) makes the file a mix of two publications: exclude it, as
        # disclosure_counts._snapshot does after its read.
        if (os.path.exists(_marker) or DC._read_state_raw(directory, _stem) != _raw0
                or DC.state_is_incomplete(directory, _stem)):
            continue
        ss = sorted(per)
        summary.append({"ticker": t, "items": items, "parsed": parsed,
                        "unparsed": items - parsed, "distinct_ids": len(all_ids),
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
    # 1006o o-14: the two outputs are written in sequence, so identical destinations would truncate
    # the summary with the sessions table and still report success.
    # 1006p B4: hard-linked outputs have different real paths but are one file, so compare with samefile
    _same = os.path.realpath(a.summary) == os.path.realpath(a.sessions)
    try:
        _same = _same or os.path.samefile(a.summary, a.sessions)
    except OSError:
        pass        # one of them does not exist yet: the realpath check above decides
    if _same:
        print("refusing: --summary and --sessions resolve to the same file (%s)"
              % os.path.realpath(a.summary))
        return 2
    summary, sessions = summarise(a.directory)
    write_tsv(a.summary, COLS, summary)
    write_tsv(a.sessions, ["ticker", "session", "n"], sessions)
    print("tickers=%d items=%d assigned=%d sessions_rows=%d" % (
        len(summary), sum(r["items"] for r in summary),
        sum(r["assigned"] for r in summary), len(sessions)))


if __name__ == "__main__":
    sys.exit(main())
