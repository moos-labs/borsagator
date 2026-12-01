#!/usr/bin/env python3
"""Tests for ci/size_lint.py: fixed synthetic inputs, boundary cases."""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import size_lint as sl  # noqa: E402

FAILS = []


def check(name, cond):
    print(("PASS " if cond else "FAIL ") + name, flush=True)
    if not cond:
        FAILS.append(name)


def fn_source(body_lines):
    """A function whose total span is exactly body_lines + 1 lines."""
    return "def f():\n" + "    pass\n" * body_lines


def main():
    max_fn, max_file, exts, excl = sl.load_config()
    check("config 400 per function", max_fn == 400)
    check("config 1500 per file", max_file == 1500)
    # function boundary: 400 lines passes, 401 warns
    check("function of exactly 400 lines: no warning",
          sl.check_source("a.py", fn_source(399), 400, 1500) == [])
    r = sl.check_source("a.py", fn_source(400), 400, 1500)
    check("function of 401 lines: one function warning",
          len(r) == 1 and r[0][2] == "function" and r[0][3] == 401)
    # file boundary: 1500 lines passes, 1501 warns
    check("file of exactly 1500 lines: no warning",
          sl.check_source("a.py", "x = 1\n" * 1500, 400, 1500) == [])
    r = sl.check_source("a.py", "x = 1\n" * 1501, 400, 1500)
    check("file of 1501 lines: one file warning",
          len(r) == 1 and r[0][2] == "file" and r[0][3] == 1501)
    check("syntax error file: no crash, no function warning",
          sl.check_source("a.py", "def (:\n", 400, 1500) == [])
    # end to end: exit 0 even with violations, annotation printed
    with tempfile.TemporaryDirectory() as d:
        subprocess.run(["git", "init", "-q", d], check=True)
        with open(os.path.join(d, "big.py"), "w") as f:
            f.write(fn_source(500))
        subprocess.run(["git", "-C", d, "add", "big.py"], check=True)
        p = subprocess.run([sys.executable, os.path.join(HERE, "size_lint.py"),
                            "--root", d], capture_output=True, text=True)
        check("violations: exit status 0", p.returncode == 0)
        check("violations: ::warning annotation printed",
              "::warning file=big.py,line=1::" in p.stdout)
        check("violations: summary says 1 warning",
              "size-lint: 1 warning(s)" in p.stdout)
    # broken config still exits 0, and the missing-config path really runs
    with tempfile.TemporaryDirectory() as d:
        subprocess.run(["git", "init", "-q", d], check=True)
        missing = os.path.join(d, "missing.json")
        try:
            sl.load_config(missing)
            raised = False
        except OSError:
            raised = True
        check("load_config(path) honours an explicit missing path", raised)
        p = subprocess.run([sys.executable, "-c",
                            "import sys; sys.path.insert(0, %r); "
                            "import size_lint as s; "
                            "s.CONFIG = %r; sys.exit(s.main([]))"
                            % (HERE, missing),
                            ], capture_output=True, text=True)
        check("missing config: exit status 0", p.returncode == 0)
        check("missing config: error path reached (no verdict message)",
              "could not run" in p.stderr and "no verdict" in p.stderr)
    # --root with no argument must not raise
    p = subprocess.run([sys.executable, os.path.join(HERE, "size_lint.py"),
                        "--root"], capture_output=True, text=True)
    check("--root without argument: exit status 0", p.returncode == 0)
    check("--root without argument: no traceback",
          "Traceback" not in p.stderr and "needs a directory" in p.stderr)
    print("FAILED: %s" % FAILS if FAILS else "ALL PASS")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
