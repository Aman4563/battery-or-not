"""Nothing is shown of the homes that are kept apart. Every home here is made up."""

import ast
from pathlib import Path

import pytest

from batteryornot.listing import City, Home, place
from batteryornot.meters import DAYS, READINGS, Refused
from batteryornot.screening import tuning_days, tuning_rows

ROOT = Path(__file__).resolve().parents[2]
HOMES = (
    Home(home="home-001", city="Mathura", group="test", hash=place("t1")),
    Home(home="home-002", city="Mathura", group="validation", hash=place("v1")),
    Home(home="home-003", city="Mathura", group="tuning", hash=place("a1")),
    Home(home="home-004", city="Bareilly", group="tuning", hash=place("a2")),
)


def file(path: Path, **use: str) -> dict[Path, City]:
    """A file from Mathura with one row for each meter."""
    rows = [f"2020-04-01 00:00:00,{kwh},240.10,0.10,50.01,{meter}" for meter, kwh in use.items()]
    path.write_text("\r\n".join([",".join(READINGS), *rows, ""]), newline="")
    return {path: "Mathura"}


def test_only_the_rows_of_tuning_homes_can_be_had(tmp_path: Path) -> None:
    files = file(tmp_path / "few.csv", t1="0.0707", a1="0.02", v1="0.0707")
    [(path, home, row)] = tuning_rows(files, HOMES)
    assert (path.name, home.home, row.kwh) == ("few.csv", "home-003", 0.02)


def test_a_meter_that_is_not_in_the_list_is_refused(tmp_path: Path) -> None:
    with pytest.raises(Refused, match="not in the list") as caught:
        list(tuning_rows(file(tmp_path / "few.csv", x9="0.0707"), HOMES))
    assert "x9" not in str(caught.value)


def test_a_meter_in_another_city_is_refused(tmp_path: Path) -> None:
    with pytest.raises(Refused, match="another city"):
        list(tuning_rows(file(tmp_path / "few.csv", a2="0.02"), HOMES))


def test_only_the_days_of_tuning_homes_can_be_had(tmp_path: Path) -> None:
    path = tmp_path / "days.csv"
    lines = [",".join(DAYS), "t1,2020-04-01,0.0707", "a1,2020-04-01,2.5", "v1,2020-04-01,0.0707"]
    path.write_text("\n".join([*lines, ""]))
    [(home, day)] = tuning_days({path: "Mathura"}, HOMES)
    assert (home.home, day.kwh) == ("home-003", 2.5)


def taken(program: str, module: str) -> set[str]:
    """What a program takes from one of our modules. The module as a whole counts as everything."""
    found = set()
    for node in ast.walk(ast.parse(program)):
        if isinstance(node, ast.ImportFrom) and node.module in (module, f"batteryornot.{module}"):
            found |= {alias.name for alias in node.names}
        elif isinstance(node, ast.Import | ast.ImportFrom) and any(
            alias.name.removeprefix("batteryornot.") == module for alias in node.names
        ):
            found.add("*")
    return found


SAFE = {
    "meters": {"READINGS", "DAYS", "Refused", "Names", "names"},
    "screening": {"tuning_rows", "tuning_days"},
}
"""What any program may take. None of it shows a reading of a home that is kept apart."""


def test_only_the_screening_opens_the_readings() -> None:
    """Whoever reads the files directly could show a home that is kept apart."""
    programs = {*(ROOT / "src").rglob("*.py"), *(ROOT / "scripts").rglob("*.py")}
    for path in programs - {ROOT / "src" / "batteryornot" / "screening.py"}:
        program = path.read_text(encoding="utf-8")
        for module, safe in SAFE.items():
            assert taken(program, module) <= safe, path


@pytest.mark.parametrize(
    "program",
    [
        "from batteryornot.meters import rows",
        "from batteryornot.meters import _lines as harmless",
        "from batteryornot.meters import *",
        "from batteryornot import meters",
        "import batteryornot.meters as m",
        "from .meters import days",
        "def later():\n    from batteryornot.screening import rows",
    ],
)
def test_a_program_that_opens_the_readings_is_seen(program: str) -> None:
    assert any(taken(program, module) - safe for module, safe in SAFE.items())
