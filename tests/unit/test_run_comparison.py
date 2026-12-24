"""What the comparison script refuses to do."""

import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "run_comparison.py"


@pytest.mark.parametrize("forecast", ["average", "similar", "known"])
@pytest.mark.parametrize("more", [["--dry-run"], ["--check-split", "maharashtra-lt1b"]])
def test_other_forecasts_are_refused_on_made_up_homes(
    forecast: str, more: list[str], tmp_path: Path
) -> None:
    out = tmp_path / "out.ndjson"
    asked = [sys.executable, str(SCRIPT), "--forecast", forecast, "--out", str(out), *more]
    done = subprocess.run(asked, capture_output=True, text=True, timeout=60)
    assert done.returncode == 2
    assert "made-up homes" in done.stderr
    assert not out.exists()
