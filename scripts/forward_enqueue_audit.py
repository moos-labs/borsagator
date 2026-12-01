#!/usr/bin/env python3
"""Forward enqueue audit for the Decision 4 trial (INS-SCI-FORWARD 10b).

Read-only. A forward month forecast matures only when the same
ticker is swept again >= 21 sessions later (scripts/ledger.py
score_forecast: closes must come from a DIFFERENT sweep). The queue
schedule (queue/schedule.json on the `queue` branch) held ONE sweep
job, POUL.CA. This audit prints, counts first, which registered
tickers have a scheduled sweep and where their post-registration
month rows stand, and emits the B1 schedule entries as data.

B1 entry form (PROVEN from worker/worker.py): legacy daily entries
share ONE job id per day (`sched-<date>`, scheduled_job_id: "the id
carries no entry id"), so a second daily entry would be skipped as
already handled. Interval entries carry a per-entry `prefix`, so each
gets its own deterministic slot id. B1 therefore uses interval form:
cadence "interval", every_minutes 1440, `minute` = minutes after local
midnight, days Sun-Thu, tz Africa/Cairo, grace 10 and catch-up 69
minutes (the worker enqueues at age <= catchup, so 69 keeps the last
catch-up before the 09:30 Cairo pre-open cutoff; 70 would fire at it).

Usage:
  python3 scripts/forward_enqueue_audit.py LEDGER_JSON [SCHEDULE_JSON]
  python3 scripts/forward_enqueue_audit.py --emit-b1
"""
import json
import re
import sys

REG_DATE = "2026-12-01"
POUL = "POUL"
TICKERS = ("ACGC ADIB AMOC ARCC ATQA CLHO COMI EFID EFIH EGAL EGAS ETEL "
           "ETRS FAIT FAITA HRHO ICFC IFAP ISPH JUFO LCSW MASR MCQE MPCO "
           "MTIE OCDI ORAS ORHD ORWE PHDC RACC RMDA SAUD SKPC SWDY "
           "TMGH").split()
ANCHOR_MINUTE = 8 * 60 + 20        # 08:20 Cairo, after POUL's 08:15
JOB_RE = re.compile(r"^sweep-lite\s+([A-Za-z0-9]+)\.CA\b")
JOB_ID_RE = re.compile(r"^[A-Za-z0-9\-]{1,40}$")


def code_of(ticker):
    return str(ticker or "").split(".")[0].upper()


def b1_entries():
    out = []
    for t in TICKERS:
        out.append({
            "id": "sched-sweep-lite-%s" % t.lower(),
            "job": "sweep-lite %s.CA market=EGX" % t,
            "cadence": "interval", "every_minutes": 1440,
            "minute": ANCHOR_MINUTE,
            "days": ["Sun", "Mon", "Tue", "Wed", "Thu"],
            "prefix": "fwd-%s-" % t.lower(),
            "grace_minutes": 10, "catchup_minutes": 69,
            "tz": "Africa/Cairo"})
    return out


def scheduled_codes(schedule):
    """Tickers the worker would actually fire. Mirrors
    worker.check_schedule: skips non-dict entries, an unknown tz, an
    entry with no parseable sweep job, an interval entry whose slot id
    is not a valid job id, and every daily entry after the first
    (daily entries share one id per day, `sched-<date>`)."""
    from zoneinfo import ZoneInfo
    codes, daily_seen = set(), False
    for e in schedule or []:
        if not isinstance(e, dict):
            continue
        try:
            ZoneInfo(e.get("tz") or "Africa/Cairo")
        except Exception:
            continue
        cad = e.get("cadence")
        if cad == "hourly":
            every = 60
        elif cad == "interval":
            try:
                every = int(e.get("every_minutes") or 0)
            except (TypeError, ValueError):
                every = 0
        else:
            every = None
        if every is None:               # legacy daily entry
            if not e.get("job") or not e.get("time"):
                continue
            first = not daily_seen
            daily_seen = True
            if not first:
                continue                # same id as the first daily entry
        else:
            if every <= 0:
                continue
            slot_id = (e.get("prefix") or "sched-") + "2026-12-01T0620Z"
            if not JOB_ID_RE.match(slot_id) or not e.get("job"):
                continue
        m = JOB_RE.match(str(e.get("job") or ""))
        if m:
            codes.add(m.group(1).upper())
    return codes


def audit(rows, schedule, reg_date=REG_DATE):
    sched = scheduled_codes(schedule)
    reg = [POUL] + list(TICKERS)
    per = {c: {"scheduled": c in sched, "rows": 0, "pending": 0,
               "matured": 0, "invalid": 0, "other": 0,
               "max_sessions": 0} for c in reg}
    other = {}
    for r in rows or []:
        if r.get("horizon") != "month":
            continue
        if str(r.get("as_of") or "")[:10] <= reg_date:
            continue
        c = code_of(r.get("ticker"))
        d = per.get(c)
        if d is None:
            other[c] = other.get(c, 0) + 1
            continue
        d["rows"] += 1
        if r.get("status") == "pending":
            d["pending"] += 1
            d["max_sessions"] = max(d["max_sessions"],
                                    int(r.get("sessions_available") or 0))
        elif r.get("status") == "matured":
            d["matured"] += 1
        elif r.get("status") == "invalid":
            d["invalid"] += 1
        else:
            d["other"] += 1
    return per, other


def render(per, other):
    n = len(per)
    nsched = sum(1 for d in per.values() if d["scheduled"])
    rows = sum(d["rows"] for d in per.values())
    L = ["FORWARD ENQUEUE AUDIT (month rows issued after %s)" % REG_DATE,
         "registered tickers: %d  with a scheduled sweep: %d  without: %d"
         % (n, nsched, n - nsched),
         "month rows: %d  = pending %d + matured %d + invalid %d + other %d"
         % (rows, sum(d["pending"] for d in per.values()),
            sum(d["matured"] for d in per.values()),
            sum(d["invalid"] for d in per.values()),
            sum(d["other"] for d in per.values())),
         "ticker scheduled rows pending matured invalid other "
         "max_sessions_available/21"]
    for c in sorted(per):
        d = per[c]
        L.append("%-6s %-9s %4d %7d %7d %7d %5d %d"
                 % (c, "yes" if d["scheduled"] else "NO", d["rows"],
                    d["pending"], d["matured"], d["invalid"], d["other"],
                    d["max_sessions"]))
    never = sorted(c for c, d in per.items() if not d["scheduled"])
    if never:
        L.append("no scheduled sweep (month rows cannot mature from "
                 "scheduled runs): " + " ".join(never))
    if other:
        L.append("rows for tickers outside the registered list: "
                 + ", ".join("%s %d" % kv for kv in sorted(other.items())))
    return "\n".join(L) + "\n"


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv == ["--emit-b1"]:
        sys.stdout.write(json.dumps(b1_entries(), indent=1) + "\n")
        return 0
    if not 1 <= len(argv) <= 2:
        print(__doc__)
        return 2
    with open(argv[0], encoding="utf-8") as f:
        led = json.load(f)
    schedule = []
    if len(argv) == 2:
        with open(argv[1], encoding="utf-8") as f:
            schedule = json.load(f)
    per, other = audit(led.get("forecasts_detail") or [], schedule)
    sys.stdout.write(render(per, other))
    return 0


if __name__ == "__main__":
    sys.exit(main())
