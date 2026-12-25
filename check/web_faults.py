"""Plant one fault at a time, run each web test file by itself, and say which tests notice it.

A file that has reported a failure and has not ended 30 seconds later counts as hanging and is stopped.
No amount is printed.
"""

import os
import re
import signal
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from faults import PYTHON, WEB, planted

BOTH = [("PYTHON ONLY: " + f[0], *f[1:]) for f in PYTHON if f[0].startswith("a home with cuts")]
FAILED = re.compile(r"^\s*not ok \d+ - (.*)$", re.M)


def watched(command, folder, out, most, after_failure):
    """Run it, and return how it ended. Its own process group is stopped at the end."""
    with out.open("w") as to:
        run = subprocess.Popen(command, cwd=folder, stdout=to, stderr=subprocess.STDOUT, start_new_session=True)
    start, seen, ended = time.monotonic(), None, "ended"
    while run.poll() is None:
        time.sleep(1)
        now = time.monotonic()
        if seen is None and FAILED.search(out.read_text("utf-8", "replace")):
            seen = now
        if (seen and now - seen > after_failure) or now - start > most:
            ended = "HANGS after its failure" if seen else "too slow"
            break
    try:
        os.killpg(run.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    return ended, round(time.monotonic() - start), run.poll()


def one(fault):
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as at:
        folder = Path(at) / "copy"
        folder.mkdir()
        planted(fault, folder)
        subprocess.run(["uv", "sync", "--locked", "--quiet"], cwd=folder, check=True)
        types = subprocess.run(["npx", "tsc", "--noEmit"], cwd=folder / "web", capture_output=True)
        files = sorted(p.name for p in (folder / "web/test").glob("*.test.ts"))

        def file(name):
            out = Path(at) / f"{name}.txt"
            ended, _, _ = watched(["node", "--test-reporter=tap", f"test/{name}"], folder / "web", out, 420, 30)
            return name, ended, FAILED.findall(out.read_text("utf-8", "replace"))

        with ThreadPoolExecutor(4) as pool:
            found = list(pool.map(file, files))
        noticed = [f"{name}: {test.strip()}" for name, _, tests in found for test in tests]
        odd = [f"{name} {ended}" for name, ended, _ in found if ended != "ended"]
        print(f"[web] {fault[0]}: types {'fine' if types.returncode == 0 else 'WRONG'}; noticed by {noticed or 'NOBODY'}; {odd or 'every file ended'}", flush=True)


def as_in_ci(fault):
    """`npm test`, as the pull request runs it, with a fault that makes the two languages differ."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as at:
        folder = Path(at) / "copy"
        folder.mkdir()
        planted(fault, folder)
        subprocess.run(["uv", "sync", "--locked", "--quiet"], cwd=folder, check=True)
        out = Path(at) / "out.txt"
        ended, seconds, code = watched(["npm", "test"], folder / "web", out, 900, 10_000)
        text = out.read_text("utf-8", "replace")
        named = [t for t in ("both engines say the same about every case", "both languages") if re.search(rf"(✖|not ok).*{t}", text)]
        print(f"[npm test] {fault[0]}: {ended} after {seconds} s, code {code}, failures printed: {len(re.findall('✖|not ok', text))}, {named}", flush=True)


if __name__ == "__main__":
    if sys.argv[1] == "ci":
        as_in_ci(next(f for f in WEB if f[0] == "the part held back stays locked in a cut"))
    else:
        for fault in (*WEB, *BOTH)[int(sys.argv[1]) :: int(sys.argv[2])]:
            one(fault)
