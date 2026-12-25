"""Nothing is shown of the homes that are kept apart. Every home here is made up."""

import ast
from pathlib import Path

import pytest

from batteryornot.listing import City, Home, place
from batteryornot.meters import READINGS, Refused
from batteryornot.screening import tuning_rows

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


def from_meters(path: Path) -> set[str]:
    """What a module takes from the reader. The reader as a whole counts as everything."""
    found = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom) and node.module == "batteryornot.meters":
            found |= {alias.name for alias in node.names}
        elif isinstance(node, ast.Import | ast.ImportFrom) and any(
            alias.name.removeprefix("batteryornot.") == "meters" for alias in node.names
        ):
            found.add("*")
    return found


def test_only_the_screening_opens_the_readings() -> None:
    """Whoever reads the files directly could show a home that is kept apart."""
    paths = [*(ROOT / "src").rglob("*.py"), *(ROOT / "scripts").rglob("*.py")]
    assert {p.name for p in paths if from_meters(p) & {"read", "rows", "*"}} == {"screening.py"}
