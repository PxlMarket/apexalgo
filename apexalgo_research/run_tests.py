#!/usr/bin/env python3
"""Run every research test suite. All of them use synthetic data: no API key, no download.

Each test file is a standalone script that exits non-zero on any failed check, so this runner
just executes them in turn and reports.

  python apexalgo_research/run_tests.py
"""
import subprocess
import sys
import time
from pathlib import Path

here = Path(__file__).parent
tests = sorted((here / "tests").glob("test_*.py"))
failed = []
for t in tests:
    start = time.time()
    r = subprocess.run([sys.executable, str(t)], cwd=here, capture_output=True, text=True)
    last = (r.stdout.strip().splitlines() or [""])[-1][:90]
    print(f"{'PASS' if r.returncode == 0 else 'FAIL'}  {time.time() - start:5.1f}s  {t.name:<36} {last}")
    if r.returncode != 0:
        failed.append(t.name)
        print(r.stdout[-3000:], r.stderr[-3000:], sep="\n")
print(f"\n{len(tests) - len(failed)} of {len(tests)} test suites pass.")
sys.exit(1 if failed else 0)
