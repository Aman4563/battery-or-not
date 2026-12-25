"""Plant one fault in Python only and say whether the tests that compare both languages notice it."""

import re
import subprocess
import tempfile
from pathlib import Path

from faults import PYTHON, planted

with tempfile.TemporaryDirectory() as at:
    folder = Path(at)
    planted(next(f for f in PYTHON if f[0].startswith("a home with cuts")), folder)
    subprocess.run(["uv", "sync", "--locked", "--quiet"], cwd=folder, check=True)
    out = subprocess.run("node --test --test-reporter=tap test/yearly.test.ts test/equal.test.ts test/year.test.ts", shell=True, cwd=folder / "web", capture_output=True, text=True).stdout
    failed = sorted({m[1].strip() for m in re.finditer(r"^\s*not ok \d+ - (.*)$", out, re.M)})
    print(f"[both] cuts ignored in Python only: {len(re.findall(r'^ *(?:not )?ok ', out, re.M))} tests, noticed by {failed or 'NOBODY'}")
