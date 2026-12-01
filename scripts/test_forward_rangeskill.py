#!/usr/bin/env python3
"""Tests for scripts/score_forward_rangeskill.py and
scripts/forward_enqueue_audit.py (INS-SCI-FORWARD 10b + 10c).

Standalone: `python3 scripts/test_forward_rangeskill.py` (stdlib only,
no network). Synthetic fixtures only; reads no live ledger.
"""
import hashlib
import importlib.util
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import score_forward_rangeskill as F  # noqa: E402
import forward_enqueue_audit as Q  # noqa: E402
R = F.R
ens_mod = F.ens_mod

CHECKS = {"pass": 0, "fail": 0}


def check(name, ok, detail=""):
    if ok:
        CHECKS["pass"] += 1
    else:
        CHECKS["fail"] += 1
        print("FAIL: %s %s" % (name, detail))


def bars(n=70, seed=1):
    out, c = [], 100.0
    for i in range(n):
        c *= 1.0 + 0.01 * math.sin(i * 1.7 + seed)
        out.append((c * 0.995, c * 1.012, c * 0.988, c))
    return out


def write_sweep(root, rel, nbars=70, level="none", base_date="2026-12-02"):
    d = os.path.join(root, rel)
    os.makedirs(os.path.join(d, "collected", "pandas-ta"), exist_ok=True)
    b = bars(nbars)
    with open(os.path.join(d, "collected", "pandas-ta", "indicators.csv"),
              "w") as f:
        f.write("Date,Open,High,Low,Close\n")
        for i, (o, h, l, c) in enumerate(b):
            day = datetime.fromordinal(
                datetime(2026, 12, 2).toordinal() - (nbars - 1 - i))
            f.write("%s,%s,%s,%s,%s\n" % (day.date().isoformat(), o, h, l, c))
    with open(os.path.join(d, "ensemble.json"), "w") as f:
        json.dump({"ticker": "ACGC.CA", "base_date": base_date,
                   "risk": {"level": level}}, f)
    return b


def row(ticker="ACGC.CA", as_of="2026-12-02", real=3.0, **kw):
    r = {"ticker": ticker, "as_of": as_of, "horizon": "month",
         "status": "matured", "realized_move_pct": real,
         "range_low_pct": -9.0, "range_high_pct": 9.0,
         "sweep": "sweeps/%s/x_%s" % (as_of, ticker)}
    r.update(kw)
    return r


tmp = tempfile.mkdtemp()
try:
    # 1/3. naive and P halves equal the replay_band_candidates arithmetic.
    b = write_sweep(tmp, "sweeps/2026-12-02/x_ACGC.CA", level="elevated")
    pairs, exc, cnt = F.build_pairs([row()], tmp)
    check("one pair scored", len(pairs) == 1 and not exc, str(exc))
    sig = R.sigmas(b)
    nh = R.half_pct(sig["s60"], "month", 1.2816, 1.0)
    ph = R.half_pct(sig["park60"], "month", ens_mod.V2_BAND_K["month"],
                    ens_mod.RISK_MULT["elevated"])
    import backtest_score as bs
    check("naive zero centre, 1.2816, mult 1.0",
          abs(pairs[0]["is_naive"] - bs.winkler_is(3.0, -nh, nh)) < 1e-9)
    check("P uses park60, month k 1.20, RISK_MULT of the sweep",
          abs(pairs[0]["is_p"] - bs.winkler_is(3.0, -ph, ph)) < 1e-9)
    check("registered naive k is 1.2816 and v2 month k is 1.20",
          F.NAIVE_K == 1.2816 and ens_mod.V2_BAND_K["month"] == 1.20)
    check("shipped arm uses the row's own range",
          abs(pairs[0]["is_shipped"] - bs.winkler_is(3.0, -9.0, 9.0)) < 1e-9)
    check("shipped arm flagged calibrated only when applied",
          pairs[0]["calibrated"] is False)
    p2, _, _ = F.build_pairs([row(band_calibration={"applied": True})], tmp)
    check("calibrated flag carried", p2[0]["calibrated"] is True)

    # 4. exclusions with reasons.
    rows = [row(as_of="2026-12-01"), row(status="pending"),
            row(dividend_gap="x"), row(realized_move_pct=None),
            row(sweep=None), row(sweep="sweeps/none/missing"),
            row(ticker="ZZZ.CA", as_of="2026-12-03")]
    p3, e3, c3 = F.build_pairs(rows, tmp)
    why = " | ".join(e["reason"] for e in e3)
    check("all excluded, none scored", len(p3) == 0 and len(e3) == 7, why)
    for needle in ("counting rule", "not matured", "dividend_gap",
                   "realized", "no sweep", "base_date"):
        check("reason mentions " + needle, needle in why, why)
    p4, e4, _ = F.build_pairs([row(horizon="week")], tmp)
    check("non-month rows ignored, not listed", not p4 and not e4)

    # 7. too few bars -> excluded with reason, never imputed.
    write_sweep(tmp, "sweeps/2026-12-04/x_FEW.CA", nbars=30,
                base_date="2026-12-02")
    p5, e5, _ = F.build_pairs([row(ticker="FEW.CA", as_of="2026-12-04",
                                   sweep="sweeps/2026-12-04/x_FEW.CA")], tmp)
    check("short history excluded with reason",
          not p5 and e5 and "Parkinson" in e5[0]["reason"]
          or (not p5 and e5 and "sigma60" in e5[0]["reason"]), str(e5))
finally:
    shutil.rmtree(tmp, ignore_errors=True)

# 5/6. cluster rule and counts-only gate.
def mkpairs(ncl, per=2):
    out = []
    for c in range(ncl):
        for t in range(per):
            out.append({"ticker": "T%d" % t, "as_of": "2026-12-%02d" % (2 + c),
                        "cluster_key": "2026-12-%02d" % (2 + c),
                        "horizon": "month", "is_naive": 10.0 + c % 3,
                        "is_p": 8.0, "in_p": c % 2 == 0,
                        "is_shipped": 9.0, "in_shipped": True})
    return out


few = mkpairs(9)
res = F.evaluate(few, reps=50)
check("fewer than 10 clusters: not gated, no arms", not res["gated"]
      and res["arms"] == {} and res["clusters"] == 9)
txt = F.render({"month_rows_seen": 18, "scored": 18, "excluded": 0,
                "clusters": 9, "tickers": 2}, [], res, pending=3)
body = txt.lower()
check("counts-only output has no statistic or verdict word",
      "counts only" in body and "coverage" not in body.replace(
          "no coverage, skill or ci printed", "")
      and "ci [" not in body and not any(
          w in txt for w in ("PASS", "FAIL", "KEEP", "REJECT", "ADOPT")))
check("counts line precedes any statistic",
      txt.index("cutoff clusters") < txt.index("counts only"))
ten = mkpairs(10)
check("same date, several tickers = one cluster",
      len({p["cluster_key"] for p in ten}) == 10 and len(ten) == 20)
r10 = F.evaluate(ten, reps=200)
check("10 clusters gated, both arms reported separately",
      r10["gated"] and set(r10["arms"]) == {"p", "shipped"})
check("bootstrap deterministic for the registered seed",
      F.boot(ten, "p", 100, F.SEED) == F.boot(ten, "p", 100, 20261125))
check("seed literal is 20261125 and reps 5000, min clusters 10",
      F.SEED == 20261125 and F.REPS == 5000 and F.MIN_CLUSTERS == 10)
sk = F.range_skill(ten, "p")
check("RangeSkill = 1 - mean IS / naive mean IS",
      abs(sk - (1 - 8.0 / (sum(p["is_naive"] for p in ten) / 20))) < 1e-9)
check("cutoff resampling carries a date's rows together",
      all(len(set(p["cluster_key"] for p in g)) == 1
          for g in [[p for p in ten if p["cluster_key"] == k]
                    for k in {p["cluster_key"] for p in ten}]))

# 8. never pooled with the grid: output is tagged forward, no grid input.
check("title marks forward path and no pooling",
      "FORWARD-PATH" in txt and "never pooled" in txt)

# 9. enqueue audit.
entries = Q.b1_entries()
check("B1 has the 36 approved tickers, POUL not duplicated",
      len(entries) == 36 and len(set(Q.TICKERS)) == 36
      and "POUL" not in Q.TICKERS and "NVDA" not in Q.TICKERS)
check("B1 ids and prefixes unique, job ids fit JOB_ID_RE (40)",
      len({e["id"] for e in entries}) == 36
      and len({e["prefix"] for e in entries}) == 36
      and all(Q.JOB_ID_RE.match(e["prefix"] + "2026-12-01T0620Z")
              for e in entries))
check("B1 is interval form with 08:20 Cairo anchor, Sun-Thu",
      all(e["cadence"] == "interval" and e["every_minutes"] == 1440
          and e["minute"] == 500 and e["tz"] == "Africa/Cairo"
          and e["days"] == ["Sun", "Mon", "Tue", "Wed", "Thu"]
          for e in entries))
sched_poul = [{"id": "sched-sweep-lite-poul",
               "job": "sweep-lite POUL.CA market=EGX", "time": "08:15"}]
per, other = Q.audit(
    [row(ticker="POUL.CA"), row(ticker="ACGC.CA", status="pending",
                                sessions_available=5),
     row(ticker="NVDA", as_of="2026-12-03"),
     row(ticker="ACGC.CA", as_of="2026-11-30")], sched_poul)
check("only POUL scheduled before B1", per["POUL"]["scheduled"]
      and not per["ACGC"]["scheduled"])
check("pending and max sessions counted, pre-registration row ignored",
      per["ACGC"]["rows"] == 1 and per["ACGC"]["pending"] == 1
      and per["ACGC"]["max_sessions"] == 5 and other == {"NVDA": 1})
per2, _ = Q.audit([], sched_poul + entries)
check("after B1 every registered ticker is scheduled",
      all(d["scheduled"] for d in per2.values()) and len(per2) == 37)
out1 = Q.render(per, other)
check("audit output deterministic, counts first",
      out1 == Q.render(per, other)
      and out1.splitlines()[1].startswith("registered tickers: 37"))
committed = os.path.join(HERE, "forward_b1_schedule_entries.json")
if os.path.exists(committed):
    with open(committed) as f:
        check("committed B1 data equals b1_entries()", json.load(f) == entries)

# B1 through the worker's own scheduler (pure function check_schedule).
try:
    spec = importlib.util.spec_from_file_location(
        "worker_mod", os.path.join(ROOT, "worker", "worker.py"))
    W = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(W)
    now = datetime(2026, 12, 6, 6, 21, tzinfo=timezone.utc)  # Sun 08:21 Cairo
    enq, _ = W.check_schedule(entries, set(), set(), now)
    ids = [j for _, j in enq]
    check("worker.check_schedule fires 36 distinct ids at 08:21 Cairo",
          len(ids) == 36 and len(set(ids)) == 36
          and all(W.JOB_ID_RE.match(i) for i in ids), str(len(ids)))
    enq2, _ = W.check_schedule(entries, set(ids), set(), now)
    check("handled ids never re-fire", enq2 == [])
    fri = datetime(2026, 12, 4, 6, 21, tzinfo=timezone.utc)
    check("no firing on Friday", W.check_schedule(entries, set(), set(),
                                                  fri)[0] == [])
    legacy = [{"id": "a", "job": "sweep-lite A.CA", "time": "08:15",
               "days": ["Sun"], "tz": "Africa/Cairo"},
              {"id": "b", "job": "sweep-lite B.CA", "time": "08:15",
               "days": ["Sun"], "tz": "Africa/Cairo"}]
    lq, _ = W.check_schedule(legacy, set(), set(), now)
    check("PROOF: legacy daily entries collide on one id (why B1 is interval "
          "form)", len({j for _, j in lq}) == 1, str(lq))
except Exception as e:  # worker import needs its own env; report, don't hide
    check("worker module importable for the scheduler checks", False,
          "%s: %s" % (type(e).__name__, e))

# 10. read-only guard: neither script opens a file for writing.
for name in ("score_forward_rangeskill.py", "forward_enqueue_audit.py"):
    src = open(os.path.join(HERE, name)).read()
    check(name + " opens nothing for writing",
          not any(w in src for w in ('"w"', "'w'", '"a"', "'a'", "git push",
                                     "os.remove", "shutil.rmtree",
                                     "os.makedirs")))
    check(name + " imports no gated module",
          not any(("import " + g) in src for g in
                  ("ledger", "ledger_publish", "band_calibration",
                   "ledger_guard_watch")))

# gated files untouched by this change (diff against main when in a repo).
try:
    changed = subprocess.run(
        ["git", "diff", "--name-only", "origin/main", "HEAD"],
        cwd=ROOT, capture_output=True, text=True, timeout=30).stdout.split()
    gated = {"scripts/ledger.py", "scripts/ledger_publish.py",
             "scripts/band_calibration.py", "scripts/ledger_guard_watch.py",
             "worker/worker.py", "scripts/ensemble.py"}
    check("no gated or frozen file in the diff", not (gated & set(changed)),
          str(gated & set(changed)))
except Exception:
    pass

print("%d passed, %d failed" % (CHECKS["pass"], CHECKS["fail"]))
sys.exit(1 if CHECKS["fail"] else 0)
