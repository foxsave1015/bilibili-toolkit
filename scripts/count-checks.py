#!/usr/bin/env python3
"""Measure the suite totals, then hold README.md to them.

    python -B scripts/count-checks.py

Why: "195 offline tests" is a claim, and it rotted twice during the split and once more when a skill was
added. unittest's own "Ran N tests" line is the single source of truth here; the sibling repository counts
assertion calls, which is a different unit, and the two must never be added together without saying so.
"""
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
SUITES = ["bili_offline_test.py", "bili_post_offline_test.py", "bili_write_offline_test.py",
          "bili_login_offline_test.py", "bili_live_offline_test.py"]

rows = []
for name in SUITES:
    path = ROOT / "tests" / name
    if not path.exists():
        # a suite named here that does not exist would inflate nothing but would hide a rename
        rows.append((name, None, False))
        continue
    proc = subprocess.run([sys.executable, "-B", str(path)], capture_output=True, text=True, timeout=300, cwd=str(ROOT))
    out = proc.stdout + proc.stderr
    match = re.search(r"Ran (\d+) tests", out)
    rows.append((name, int(match.group(1)) if match else None, proc.returncode == 0))

total = sum(n for _n, n, _ok in rows if n)
print("measured, per suite:")
for name, count, ok in rows:
    print(f"  {count if count is not None else 'MISSING':>5} tests  {name}{'' if ok else '   <- FAILED OR ABSENT'}")
print(f"  {total:>5} total across {sum(1 for _n, c, _o in rows if c)} suites")

problems = [name for name, _c, ok in rows if not ok]
readme = (ROOT / "README.md").read_text(encoding="utf-8")
claim = re.search(r"(\d{2,4})\s+offline tests", readme)
if claim:
    quoted = int(claim.group(1))
    if quoted != total:
        problems.append(f"README.md quotes {quoted} offline tests; the suites measure {total}")
also = re.findall(r"#\s*(\d{2,4})\s+tests", readme)
for value in also:
    if int(value) not in {n for _n, n, _ok in rows if n}:
        problems.append(f"README.md quotes {value} tests for a suite; no suite measures that")

if problems:
    print("\nCOUNT CHECK FAILED")
    for p in problems:
        print(" - " + p)
    print("\nfix the document, do not edit this script to forgive it.")
    sys.exit(1)
print("\nevery quoted suite total in README.md matches the measured numbers")
