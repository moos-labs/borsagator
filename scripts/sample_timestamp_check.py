#!/usr/bin/env python3
"""Stratified sample of harvest items for the EGX NewsDetails timestamp check
(INS-IMPROVE-174). Stdlib only, seeded, descriptive.

Strata (my design): for each year 2022..2026, 4 items: 2 stamped on a trading
day (Sun-Thu) before 14:30 (14:29 and earlier), 1 stamped on a trading day at or
after 14:30 (the shared DC.CLOSE session rule, so 14:30 advances to the next
session), 1
stamped on Friday or Saturday. Only items with an egx.com.eg downloads
attachment (its numeric prefix is the candidate EGX NewsID) are eligible. At
most one item per ticker within a year; FAITA is skipped (same company as
FAIT). Seed 20261125, fixed iteration order (sorted tickers, file order).
"""
import datetime as dt
import json
import os
import random
import re
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import disclosure_counts as DC  # noqa: E402

SEED = 20261125
YEARS = (2022, 2023, 2024, 2025, 2026)
STRATA = (("pre-close trading day", 2), ("after-close trading day", 1),
          ("Friday or Saturday", 1))


def cls(t):
    if t.date().weekday() not in DC.TRADING_DAYS:
        return "Friday or Saturday"
    return "after-close trading day" if (t.hour, t.minute) >= DC.CLOSE \
        else "pre-close trading day"   # 992a: same cutoff as DC.session_date


def candidates(directory):
    out = []
    for fn in sorted(os.listdir(directory)):
        if not fn.endswith(".jsonl") or fn == "FAITA.jsonl":
            continue
        tk = fn[:-6]
        with open(os.path.join(directory, fn), encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                r = json.loads(line)
                t = DC.parse_stamp(r.get("date"))
                if t is None:
                    continue
                nid = None
                for u in r.get("attachments") or []:
                    m = re.search(r"egx\.com\.eg/downloads/[^/]+/(\d+)_", str(u))
                    if m:
                        nid = m.group(1)
                        break
                if nid is None:
                    continue
                out.append({"ticker": tk, "mubasher_id": str(r.get("id")),
                            "stamp": r["date"], "year": t.year,
                            "stratum": cls(t), "candidate_news_id": nid,
                            "session_rule": DC.session_date(t),
                            "headline": (r.get("headline") or "")[:90]})
    return out


def pick(cands, seed=SEED):
    rng = random.Random(seed)
    chosen = []
    for y in YEARS:
        used = set()
        for name, n in STRATA:
            pool = [c for c in cands if c["year"] == y and c["stratum"] == name
                    and c["ticker"] not in used]
            for _ in range(n):
                pool = [c for c in pool if c["ticker"] not in used]
                if not pool:
                    break
                c = rng.choice(pool)
                used.add(c["ticker"])
                chosen.append(c)
    return chosen


def main(argv=None):
    d = (argv or sys.argv[1:])[0]
    out = (argv or sys.argv[1:])[1]
    ch = pick(candidates(d))
    with open(out, "w", encoding="utf-8") as f:
        json.dump(ch, f, indent=1, ensure_ascii=False)
    print("sampled %d" % len(ch))
    for c in ch:
        print(c["year"], c["ticker"], c["stamp"], c["stratum"], c["candidate_news_id"])


if __name__ == "__main__":
    main()
