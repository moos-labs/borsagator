#!/usr/bin/env python3
"""Tests for reconcile_ewma94_canonical.py (INS-IMPROVE-170 part 2). Fixed
synthetic inputs. __main__ guard deliberate."""
import importlib.util
import os
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "scripts"))
C = {"pass": 0, "fail": 0}


def check(name, ok, detail=""):
    C["pass" if ok else "fail"] += 1
    if not ok:
        print("FAIL %s %s" % (name, detail))


spec = importlib.util.spec_from_file_location("rc", os.path.join(HERE, "reconcile_ewma94_canonical.py"))
M = importlib.util.module_from_spec(spec)
sys.modules["rc"] = M
spec.loader.exec_module(M)


def pr(d, t, n, c):
    return {"as_of": d, "ticker": t, "is_naive": n, "is_ch": c}


def test_skill_and_draws():
    pairs = [pr("d1", "A", 10.0, 5.0), pr("d2", "A", 10.0, 15.0), pr("d3", "B", 10.0, 5.0)]
    check("skill = 1 - sum is_ch / sum is_naive", abs(M.skill(pairs) - (1 - 25.0 / 30.0)) < 1e-12)
    d = M.draws(pairs, 1, 300, 7)
    check("1-cluster draws take only single-date values", set(round(x, 6) for x in d) <= {0.5, -0.5})
    check("both values appear", {round(x, 6) for x in d} == {0.5, -0.5}, str(set(d)))
    check("same seed same draws", M.draws(pairs, 2, 50, 3) == M.draws(pairs, 2, 50, 3))
    d2 = {round(x, 6) for x in M.draws(pairs, 2, 200, 3)}
    check("2-cluster draws pool two dates", d2 == {0.0, 0.5}, str(d2))
    import random
    rng = random.Random(3)
    first = rng.sample(["d1", "d2", "d3"], 1)[0]
    exp = {"d1": 0.5, "d2": -0.5, "d3": 0.5}[first]
    check("seed drives the first draw", abs(M.draws(pairs, 1, 1, 3)[0] - exp) < 1e-12)


def test_screen_rows_shape():
    d = tempfile.mkdtemp()
    check("empty history gives no rows", M.screen_rows(d) == [])


def main():
    for t in (test_skill_and_draws, test_screen_rows_shape):
        t()
    print("test_reconcile_ewma94_canonical: %d passed, %d failed" % (C["pass"], C["fail"]))
    return 1 if C["fail"] else 0


if __name__ == "__main__":
    sys.exit(main())
