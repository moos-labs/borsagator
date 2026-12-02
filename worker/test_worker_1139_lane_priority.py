#!/usr/bin/env python3
"""Regression tests for issue #1139: an entry carrying
``"priority": true`` sorts into a lane ahead of lane 0 in
``_lane_sorted``, so a bulk job (the gdelt year seed) can jump a
saturated guard/watch lane without cancelling any guard.

Pinned behavior:
- priority entry claims before any ledger-guard / ledger-watchdog
  entry, wherever it sits in the file;
- guard/watch still claims before ordinary lane-1 work (the #610
  rule is unchanged for entries without the field);
- the sort is stable: FIFO order is preserved inside each of the
  three lanes;
- the boost requires strict JSON ``true``: ``false``, the string
  "true", 1 and missing keys behave exactly as today;
- non-dict entries never raise and stay in lane 1.

`_lane_sorted` is pure (no I/O, no globals), so every case runs
directly. Harness-first: FAILS on pristine main (no priority lane)
and PASSES on the fixed tree. Stdlib only.

Run: python3 worker/test_worker_1139_lane_priority.py (exit 0 = all pass).
"""
import os
import sys
import tempfile
from pathlib import Path

_TMP = Path(tempfile.mkdtemp(prefix="gator1139-lane-test-"))
os.environ["GATOR_ROOT"] = str(_TMP)

_HERE = Path(os.path.abspath(__file__)).parent
sys.path.insert(0, str(_HERE))

import worker  # noqa: E402

PASSED = 0


def check(name, cond):
    global PASSED
    assert cond, name
    PASSED += 1
    print(f"pass: {name}")


def guard(slot):
    return {"id": f"guard-{slot}", "job": "ledger-guard"}


def watch(slot):
    return {"id": f"watch-{slot}", "job": "ledger-watchdog"}


def bulk(name):
    return {"id": name, "job": "gdelt-fetch --start 20200101000000"}


def prio(name):
    return {"id": name, "job": "gdelt-fetch --start 20200101000000",
            "priority": True}


def ids(jobs):
    return [j["id"] if isinstance(j, dict) else j for j in jobs]


def test_priority_before_guard():
    jobs = [guard("2026-12-02T0047Z"), prio("gdelt-seed-2020-year")]
    out = worker._lane_sorted(jobs)
    check("priority entry sorts ahead of a guard",
          ids(out) == ["gdelt-seed-2020-year", "guard-2026-12-02T0047Z"])


def test_priority_before_guard_regardless_of_position():
    jobs = [guard("a"), watch("b"), bulk("bulk-1"), prio("bulk-2")]
    out = worker._lane_sorted(jobs)
    check("priority first even from the back of the queue",
          ids(out)[0] == "bulk-2")
    check("guard lane keeps its order after the priority lane",
          ids(out)[1:3] == ["guard-a", "watch-b"])
    check("ordinary bulk work stays last", ids(out)[3] == "bulk-1")


def test_guard_still_before_normal_without_priority():
    jobs = [bulk("bulk-1"), guard("2026-12-02T0147Z"), bulk("bulk-2")]
    out = worker._lane_sorted(jobs)
    check("#610 rule intact: guard before ordinary work",
          ids(out) == ["guard-2026-12-02T0147Z", "bulk-1", "bulk-2"])


def test_stable_fifo_within_each_lane():
    jobs = [bulk("n1"), prio("p1"), guard("g1"), prio("p2"),
            watch("w1"), bulk("n2"), guard("g2")]
    out = worker._lane_sorted(jobs)
    check("FIFO inside the priority lane", ids(out)[:2] == ["p1", "p2"])
    check("FIFO inside the guard lane",
          ids(out)[2:5] == ["guard-g1", "watch-w1", "guard-g2"])
    check("FIFO inside the normal lane", ids(out)[5:] == ["n1", "n2"])


def test_non_true_priority_never_boosts():
    for bad in (False, "true", 1, "yes"):
        job = {"id": f"bulk-{bad!r}", "job": "gdelt-fetch --x",
               "priority": bad}
        out = worker._lane_sorted([guard("g1"), job])
        check(f"priority={bad!r} does not boost",
              ids(out)[0] == "guard-g1")


def test_entry_without_field_behaves_as_today():
    jobs = [bulk("bulk-1"), watch("w1")]
    out = worker._lane_sorted(jobs)
    check("missing field: watchdog still wins",
          ids(out) == ["watch-w1", "bulk-1"])


def test_non_dict_entries_never_raise():
    jobs = ["garbage", 42, None, prio("p1"), guard("g1")]
    out = worker._lane_sorted(jobs)
    check("non-dict entries stay lane 1 and never raise",
          ids(out) == ["p1", "guard-g1", "garbage", 42, None])


def test_priority_on_guard_entry_still_first():
    jobs = [guard("g1"), {"id": "manual-guard-1", "job": "ledger-guard",
                          "priority": True}]
    out = worker._lane_sorted(jobs)
    check("a priority guard claims ahead of ordinary guards",
          ids(out) == ["manual-guard-1", "guard-g1"])


def main():
    test_priority_before_guard()
    test_priority_before_guard_regardless_of_position()
    test_guard_still_before_normal_without_priority()
    test_stable_fifo_within_each_lane()
    test_non_true_priority_never_boosts()
    test_entry_without_field_behaves_as_today()
    test_non_dict_entries_never_raise()
    test_priority_on_guard_entry_still_first()
    print(f"\n{PASSED} passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
