#!/usr/bin/env python3
"""Size lint ceiling (INS-FILESIZE-7): WARNING only, never fails.

Limits live in ci/size_lint.json: 400 lines per function, 1500 lines per
file. Every violation prints a GitHub ::warning:: annotation and a summary
line. The exit status is 0 whatever is found; only a broken config or an
unexpected internal error is reported on stderr, still with exit 0, so the
lint can never fail a gate. No file is split or changed by this lint.

    python3 ci/size_lint.py [--root DIR]
"""
import ast
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG = os.path.join(HERE, "size_lint.json")


def load_config(path=None):
    path = path or CONFIG  # resolved at call time, so CONFIG can be patched
    with open(path, encoding="utf-8") as f:
        cfg = json.load(f)
    return (int(cfg["max_function_lines"]), int(cfg["max_file_lines"]),
            tuple(cfg.get("extensions", [".py"])),
            tuple(cfg.get("exclude_prefixes", [])))


def tracked_files(root):
    out = subprocess.run(["git", "-C", root, "ls-files"],
                         capture_output=True, text=True, check=True)
    return [p for p in out.stdout.splitlines() if p]


def check_source(path, source, max_fn, max_file):
    """Return a list of (path, line, kind, size, limit, name)."""
    found = []
    total = len(source.splitlines())
    if total > max_file:
        found.append((path, 1, "file", total, max_file, path))
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return found
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            size = node.end_lineno - node.lineno + 1
            if size > max_fn:
                found.append((path, node.lineno, "function", size,
                              max_fn, node.name))
    return found


def scan(root, max_fn, max_file, exts, excludes):
    found = []
    for rel in tracked_files(root):
        if not rel.endswith(exts) or rel.startswith(excludes):
            continue
        try:
            with open(os.path.join(root, rel), encoding="utf-8") as f:
                source = f.read()
        except (OSError, UnicodeDecodeError):
            continue
        found.extend(check_source(rel, source, max_fn, max_file))
    return found


def main(argv):
    root = os.getcwd()
    if "--root" in argv:
        i = argv.index("--root")
        if i + 1 >= len(argv):
            print("size-lint: --root needs a directory argument; "
                  "no verdict", file=sys.stderr)
            return 0
        root = argv[i + 1]
    try:
        max_fn, max_file, exts, excludes = load_config()
        found = scan(root, max_fn, max_file, exts, excludes)
    except Exception as e:  # warning-only: never fail the gate
        print(f"size-lint: could not run ({type(e).__name__}: {e}); "
              "no verdict", file=sys.stderr)
        return 0
    for path, line, kind, size, limit, name in found:
        what = (f"file has {size} lines (ceiling {limit})" if kind == "file"
                else f"function {name} has {size} lines (ceiling {limit})")
        print(f"::warning file={path},line={line}::size-lint: {what}")
    print(f"size-lint: {len(found)} warning(s); limits {max_fn} lines per "
          f"function, {max_file} per file; warning only, exit 0")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
