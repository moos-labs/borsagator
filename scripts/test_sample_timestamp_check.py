#!/usr/bin/env python3
"""Tests for scripts/sample_timestamp_check.py pick() on fixed synthetic candidates (992b)."""
import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sample_timestamp_check as T  # noqa: E402

PASSED = FAILED = 0
PRE, AFT, FRI = "pre-close trading day", "after-close trading day", "Friday or Saturday"


def check(name, cond, detail=""):
    global PASSED, FAILED
    if cond:
        PASSED += 1
    else:
        FAILED += 1
        print("FAIL: %s %s" % (name, detail))


def c(t, st, y=2022):
    return {"year": y, "ticker": t, "stratum": st}


def only(ch, y=2022):
    return sorted((x["stratum"], x["ticker"]) for x in ch if x["year"] == y)


def test_quota_feasible_for_every_seed():
    # A and B are pre-close candidates; B is also the ONLY after-close candidate; D is the only Friday one.
    # A greedy draw that takes B for a pre-close slot loses the after-close slot.
    cands = [c("A", PRE), c("B", PRE), c("B", AFT), c("C", PRE), c("D", FRI)]
    bad = 0
    for seed in range(200):
        ch = T.pick(cands, seed)
        got = only(ch)
        if len(got) != 4 or [s for s, _ in got].count(PRE) != 2 or (AFT, "B") not in got:
            bad += 1
        check("one ticker once (seed %d)" % seed, len({t for _, t in got}) == len(got))
    check("992b: every seed gives the 4-item sample (2 pre, B after, D Friday)", bad == 0, str(bad))


def test_unchanged_when_nothing_conflicts():
    # plain case: disjoint tickers; the result equals a hand-run plain greedy draw with the same rng
    import random
    cands = [c("T%d" % i, PRE) for i in range(6)] + [c("U%d" % i, AFT) for i in range(3)] + \
            [c("V%d" % i, FRI) for i in range(3)]
    rng = random.Random(7)
    exp = []
    for name, n in T.STRATA:
        used = {x["ticker"] for x in exp}
        for _ in range(n):
            pool = [x for x in cands if x["stratum"] == name and x["ticker"] not in used]
            x = rng.choice(pool)
            used.add(x["ticker"])
            exp.append(x)
    got = T.pick(cands, 7)
    check("992b: with no conflict the seeded draw equals the plain greedy draw",
          [(x["ticker"]) for x in got if x["year"] == 2022] == [x["ticker"] for x in exp],
          str(only(got)))


def test_shortfall_is_real_only():
    cands = [c("A", PRE), c("A", AFT), c("A", FRI)]   # one ticker only: one item is the maximum
    got = T.pick(cands, 1)
    check("992b: a genuinely infeasible year yields the maximum (1)", len(only(got)) == 1, str(got))
    check("no candidates gives nothing", T.pick([], 1) == [])


def test_years_independent():
    cands = [c("A", PRE), c("B", PRE), c("C", PRE), c("B", AFT), c("D", FRI)] + \
            [c("A", PRE, 2023), c("B", PRE, 2023), c("C", PRE, 2023), c("B", AFT, 2023), c("D", FRI, 2023)]
    got = T.pick(cands, 3)
    check("992b: both years reach 4", len(only(got, 2022)) == 4 and len(only(got, 2023)) == 4, str(got))


def test_992c_main_argparse():
    """992c c-1: main parses the supplied list with argparse; --help and missing arguments are argparse's
    (SystemExit), and main([]) never falls back to the process arguments."""
    import contextlib
    import io
    import json
    import tempfile

    def run(argv):
        so, se = io.StringIO(), io.StringIO()
        code = None
        try:
            with contextlib.redirect_stdout(so), contextlib.redirect_stderr(se):
                T.main(argv)
        except SystemExit as e:
            code = e.code
        return code, so.getvalue(), se.getvalue()
    d = tempfile.mkdtemp()
    out = os.path.join(d, "o.json")
    saved = sys.argv
    sys.argv = ["x", d, out]       # a valid pair in the process arguments: main([]) must NOT use it
    try:
        code, so, se = run([])
    finally:
        sys.argv = saved
    check("992c: main([]) is a usage error (exit 2), not an IndexError and not the process arguments",
          code == 2 and "input_dir" in se and "output_file" in se and not os.path.exists(out), str((code, se)))
    code, so, se = run([d])
    check("992c: one argument is a usage error naming the missing output_file", code == 2 and "output_file" in se, str((code, se)))
    code, so, se = run(["--help"])
    check("992c: --help exits 0 and names both positionals", code == 0 and "input_dir" in so and "output_file" in so, str((code, so)))
    code, so, se = run([d, out])
    check("992c: a valid pair runs and writes the output file",
          code is None and os.path.exists(out) and json.load(open(out)) == [] and "sampled 0" in so, str((code, so, se)))


if __name__ == "__main__":
    test_992c_main_argparse()
    test_quota_feasible_for_every_seed()
    test_unchanged_when_nothing_conflicts()
    test_shortfall_is_real_only()
    test_years_independent()
    print("passed %d failed %d" % (PASSED, FAILED))
    sys.exit(1 if FAILED else 0)
