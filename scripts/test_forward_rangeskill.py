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

# 5/6. cluster rule and counts-only gate (per arm).
def mkpairs(ncl, per=2, shipped_from=0):
    out = []
    for c in range(ncl):
        for t in range(per):
            out.append({"ticker": "T%d" % t, "as_of": "2026-12-%02d" % (2 + c),
                        "cluster_key": "2026-12-%02d" % (2 + c),
                        "sweep": "s%d_%d" % (c, t),
                        "horizon": "month", "is_naive": 10.0 + c % 3,
                        "is_p": 8.0, "in_p": (t + c) % 5 != 0,
                        "is_shipped": 9.0 if c >= shipped_from else None,
                        "in_shipped": True if c >= shipped_from else None})
    return out


def counts_for(pairs):
    return {"month_rows_seen": len(pairs), "captures_seen": len(pairs),
            "captures": len({p["sweep"] for p in pairs}),
            "scored": len(pairs), "excluded": 0,
            "clusters": len({p["cluster_key"] for p in pairs}),
            "tickers": len({p["ticker"] for p in pairs})}


few = mkpairs(9)
res = F.evaluate(few, reps=50)
check("fewer than 10 clusters: no arm gated, no statistic",
      not res["gated"] and res["clusters"] == 9 and res["gate_p"] is None
      and all(not a["gated"] and "range_skill" not in a
              for a in res["arms"].values()))
txt = F.render(counts_for(few), [], res, pending=3)
body = txt.lower()
check("counts-only output has no statistic or verdict word",
      body.count("counts only") == 2 and "ci [" not in body
      and "coverage 0" not in body and not any(
          w in txt for w in ("PASS", "FAIL", "KEEP", "REJECT", "ADOPT",
                             "ADOPTION GATE")))
check("render prints captures, rows, clusters before any statistic",
      txt.index("captures:") < txt.index("cutoff clusters")
      < txt.index("counts only"))
check("render prints the distinct capture count", "captures: 18 scored of 18"
      in txt)
ten = mkpairs(10)
r10 = F.evaluate(ten, reps=200)
check("10 clusters gated, both arms reported separately",
      r10["gated"] and all(a["gated"] for a in r10["arms"].values()))
check("bootstrap deterministic for the registered seed",
      F.boot(ten, "p", 100, F.SEED) == F.boot(ten, "p", 100, 20261125))
check("seed literal is 20261125 and reps 5000, min clusters 10",
      F.SEED == 20261125 and F.REPS == 5000 and F.MIN_CLUSTERS == 10)
sk = F.range_skill(ten, "p")
check("RangeSkill = 1 - mean IS / naive mean IS",
      abs(sk - (1 - 8.0 / (sum(p["is_naive"] for p in ten) / 20))) < 1e-9)

# bootstrap really resamples cutoff dates (exercises boot itself):
# cluster A all covered, cluster B none; a draw of whole clusters can
# only give coverage 0, 0.5 or 1.
two = [{"ticker": "T", "cluster_key": k, "is_naive": 10.0, "is_p": 8.0,
        "in_p": k == "A", "is_shipped": 8.0, "in_shipped": k == "A",
        "as_of": k} for k in ("A", "A", "A", "B", "B", "B")]
_, covs = F.boot(two, "p", 300, F.SEED)
check("boot resamples whole cutoff dates, not rows",
      set(round(c, 6) for c in covs) <= {0.0, 0.5, 1.0}
      and {0.0, 0.5, 1.0} <= set(round(c, 6) for c in covs), str(set(covs)))

# M2: per-arm gate. P has 10 clusters, shipped only 9 usable ones.
mixed = mkpairs(10, shipped_from=1)
rm = F.evaluate(mixed, reps=100)
check("arm gated on its own usable clusters (P yes, shipped no)",
      rm["arms"]["p"]["gated"] and not rm["arms"]["shipped"]["gated"]
      and rm["arms"]["shipped"]["clusters"] == 9
      and "range_skill" not in rm["arms"]["shipped"])
tm = F.render(counts_for(mixed), [], rm)
check("under-bar shipped arm prints counts only beside a gated P",
      "shipped band" in tm and "counts only" in tm
      and "RangeSkill" in tm.split("counts only")[0])

# M3: adoption verdict for P (prereg section 4).
check("verdict: PASS when skill CI lo > 0 and coverage CI overlaps band",
      r10["gate_p"]["passed"] is True, str(r10["gate_p"]))
check("verdict word printed above the bar", "ADOPTION GATE" in
      F.render(counts_for(ten), [], r10) and "PASS" in
      F.render(counts_for(ten), [], r10))
bad = [dict(p, is_p=p["is_naive"] + 5.0) for p in ten]
rb = F.evaluate(bad, reps=100)
check("verdict: FAIL when skill CI lower bound is not > 0",
      rb["gate_p"]["passed"] is False
      and any("RangeSkill CI lower bound" in w
              for w in rb["gate_p"]["reasons"]), str(rb["gate_p"]))
nocov = [dict(p, in_p=False) for p in ten]
rn = F.evaluate(nocov, reps=100)
check("verdict: FAIL when coverage CI misses [0.75, 0.85]",
      rn["gate_p"]["passed"] is False
      and any("coverage CI" in w for w in rn["gate_p"]["reasons"]))
check("shipped arm never produces a verdict",
      "gate_p" in r10 and not any("shipped" in w for w in
                                  r10["gate_p"]["reasons"] or [""]))

# 8. never pooled with the grid: output is tagged forward.
check("title marks forward path and no pooling",
      "FORWARD-PATH" in txt and "never pooled" in txt)

# M1 / M4 / M5 with real fixtures.
tmp2 = tempfile.mkdtemp()
try:
    # M1: flat 60+ bar history: zero sigma is scored as a zero-width band.
    d = os.path.join(tmp2, "sweeps/2026-12-03/x_FLAT.CA")
    os.makedirs(os.path.join(d, "collected", "pandas-ta"))
    with open(os.path.join(d, "collected", "pandas-ta",
                           "indicators.csv"), "w") as f:
        f.write("Date,Open,High,Low,Close\n")
        for i in range(70):
            day = datetime.fromordinal(datetime(2026, 12, 2).toordinal()
                                       - (69 - i))
            f.write("%s,10,10,10,10\n" % day.date().isoformat())
    with open(os.path.join(d, "ensemble.json"), "w") as f:
        json.dump({"base_date": "2026-12-02", "risk": {"level": "none"}}, f)
    pz, ez, _ = F.build_pairs([row(ticker="FLAT.CA", as_of="2026-12-03",
                                   sweep="sweeps/2026-12-03/x_FLAT.CA")],
                              tmp2)
    check("zero sigma is scored (zero-width band), not dropped",
          len(pz) == 1 and not ez, str(ez))
    check("zero-width band Winkler = 2/alpha x miss (3.0 pp -> 30)",
          abs(pz[0]["is_p"] - 30.0) < 1e-9
          and abs(pz[0]["is_naive"] - 30.0) < 1e-9
          and pz[0]["in_p"] is False)

    # M4: a read/parse failure drops the row with a reason, no crash.
    write_sweep(tmp2, "sweeps/2026-12-02/x_ACGC.CA")
    orig = R.read_ohlc
    for exc in (FileNotFoundError("gone"), OSError("io"), KeyError("k"),
                TypeError("t")):
        def boom(*a, _e=exc, **k):
            raise _e
        R.read_ohlc = boom
        try:
            pe, ee, ce = F.build_pairs([row(), row(as_of="2026-12-02")],
                                       tmp2)
        finally:
            R.read_ohlc = orig
        check("%s drops rows with a reason, run continues"
              % type(exc).__name__,
              not pe and len(ee) == 2 and all(
                  type(exc).__name__ in e["reason"] for e in ee), str(ee))
    pe2, ee2, _ = F.build_pairs([{"horizon": "month"}], tmp2)
    check("a row missing every field is excluded, not a KeyError",
          not pe2 and len(ee2) == 1)

    # M5: a late sweep over the same bars stays in ONE cluster.
    write_sweep(tmp2, "sweeps/2026-12-04/x_LATE.CA", base_date="2026-12-02")
    write_sweep(tmp2, "sweeps/2026-12-02/x_ONTIME.CA",
                base_date="2026-12-02")
    pl, el, cl = F.build_pairs(
        [row(ticker="LATE.CA", as_of="2026-12-04",
             sweep="sweeps/2026-12-04/x_LATE.CA"),
         row(ticker="ONTIME.CA", as_of="2026-12-02",
             sweep="sweeps/2026-12-02/x_ONTIME.CA")], tmp2)
    check("late sweep (as_of 12-04, bars to 12-02) clusters with the "
          "on-time one on the information-set date",
          len(pl) == 2 and {p["cluster_key"] for p in pl}
          == {"2026-12-02"} and cl["clusters"] == 1, str(pl))
    check("cluster key is the date the bars were read as of",
          all(p["cluster_key"] == p["cut"] for p in pl))
finally:
    shutil.rmtree(tmp2, ignore_errors=True)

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
check("B1 is interval form with 08:20 Cairo anchor, catch-up 69, Sun-Thu",
      all(e["cadence"] == "interval" and e["every_minutes"] == 1440
          and e["minute"] == 500 and e["tz"] == "Africa/Cairo"
          and e["catchup_minutes"] == 69 and e["grace_minutes"] == 10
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
    on = datetime(2026, 12, 6, 7, 29, tzinfo=timezone.utc)   # 09:29 Cairo
    off = datetime(2026, 12, 6, 7, 30, tzinfo=timezone.utc)  # 09:30 Cairo
    check("catch-up 69: a slot 69 min late still enqueues (09:29)",
          len(W.check_schedule(entries, set(), set(), on)[0]) == 36)
    check("catch-up 69: nothing enqueues at the 09:30 pre-open cutoff",
          W.check_schedule(entries, set(), set(), off)[0] == [])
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

# Audit: invalid rows reconcile; scheduled_codes mirrors the worker.
rows_a = [row(ticker="ACGC.CA", status="pending", sessions_available=2),
          row(ticker="ACGC.CA", status="matured", as_of="2026-12-03"),
          row(ticker="ACGC.CA", status="invalid", as_of="2026-12-04"),
          row(ticker="ACGC.CA", status="error", as_of="2026-12-05")]
pa, _ = Q.audit(rows_a, [])
da = pa["ACGC"]
check("audit counts invalid and other separately and reconciles",
      da["rows"] == 4 and da["pending"] == 1 and da["matured"] == 1
      and da["invalid"] == 1 and da["other"] == 1
      and da["rows"] == da["pending"] + da["matured"] + da["invalid"]
      + da["other"])
ta = Q.render(pa, {})
check("audit render shows the reconciliation line",
      "= pending 1 + matured 1 + invalid 1 + other 1" in ta)
good = dict(Q.b1_entries()[0])
daily_a = {"id": "a", "job": "sweep-lite AAAA.CA market=EGX",
           "time": "08:15", "days": ["Sun"], "tz": "Africa/Cairo"}
daily_b = dict(daily_a, id="b", job="sweep-lite BBBB.CA market=EGX")
check("scheduled_codes counts a valid interval entry",
      Q.scheduled_codes([good]) == {"ACGC"})
check("daily entry sharing the day-slot id: only the first counts",
      Q.scheduled_codes([daily_a, daily_b]) == {"AAAA"})
check("invalid slot id (prefix too long / bad chars) not counted",
      Q.scheduled_codes([dict(good, prefix="x" * 30)]) == set()
      and Q.scheduled_codes([dict(good, prefix="a_b.")]) == set())
check("unparseable job, no job, bad tz, bad every, non-dict not counted",
      Q.scheduled_codes([dict(good, job="run something"),
                         dict(good, job=None), dict(good, tz="Nope/Zone"),
                         dict(good, every_minutes=0),
                         dict(good, every_minutes="x"), "junk", None])
      == set())
check("daily entry without job or time not counted and does not take "
      "the day slot",
      Q.scheduled_codes([{"id": "z", "time": "08:15"}, daily_a])
      == {"AAAA"})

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

# gated files untouched by this change: diff merge-base..HEAD, and fail
# loudly when git itself fails (a silent skip would hide a gated edit).
GATED = {"scripts/ledger.py", "scripts/ledger_publish.py",
         "scripts/band_calibration.py", "scripts/ledger_guard_watch.py",
         "worker/worker.py", "scripts/ensemble.py"}


def gated_in_diff(base="origin/main"):
    """(changed set or None, error text). None means git failed."""
    try:
        mb = subprocess.run(["git", "merge-base", base, "HEAD"], cwd=ROOT,
                            capture_output=True, text=True, timeout=30)
        if mb.returncode != 0:
            return None, "merge-base exit %d: %s" % (mb.returncode,
                                                     mb.stderr.strip())
        base_sha = mb.stdout.strip()
        d = subprocess.run(["git", "diff", "--name-only", base_sha, "HEAD"],
                           cwd=ROOT, capture_output=True, text=True,
                           timeout=30)
        if d.returncode != 0:
            return None, "diff exit %d: %s" % (d.returncode,
                                               d.stderr.strip())
        return set(d.stdout.split()), ""
    except Exception as e:
        return None, "%s: %s" % (type(e).__name__, e)


sys.path.insert(0, os.path.join(ROOT, "ci"))
import gated_exemptions as GE  # noqa: E402


def blob_of(path):
    """git blob id of `path` in the tree under test, or None."""
    r = subprocess.run(["git", "rev-parse", "HEAD:" + path], cwd=ROOT, capture_output=True, text=True, timeout=30)
    return r.stdout.strip() if r.returncode == 0 and r.stdout.strip() else None


changed, err = gated_in_diff()
check("git diff merge-base..HEAD succeeded (a failure is a test failure)",
      changed is not None, err)
if changed is not None:
    # ci/gated_exemptions.py: a gated file passes only with a per-PR, per-content record in a CI pull_request run
    # for that PR; locally or with any other environment nothing is exempt (fails closed).
    _left = GE.uncovered(GATED & changed, os.environ, GE.load_records(ROOT), blob_of)
    check("no gated or frozen file in merge-base..HEAD (except one covered by a ci/gated_exemptions.json record "
          "for this CI PR)", not _left, str(_left))
bogus, berr = gated_in_diff("refs/heads/does-not-exist-xyz")
check("gated-file check reports failure when git fails",
      bogus is None and berr != "")

print("%d passed, %d failed" % (CHECKS["pass"], CHECKS["fail"]))
sys.exit(1 if CHECKS["fail"] else 0)
