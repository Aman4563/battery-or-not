"""Homes that are kept apart show whether they can be used, or why not, and nothing else.

Every home here is made up. The ones kept apart use an amount that no other home uses, so it is seen
at once if it gets out.
"""

import ast
import re
import subprocess
import sys
from collections.abc import Iterator
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
from typer.testing import CliRunner

from batteryornot import cli, listing, screening
from batteryornot.listing import City, Group, Home, place
from batteryornot.meters import DAYS, READINGS, Refused
from batteryornot.real_homes import (
    FEW_HOURS,
    INDIA,
    LONG_GAP,
    NO_DONOR,
    NO_USE,
    SOURCE_ENDS,
    Dropped,
    Reading,
)
from batteryornot.screening import Verdict, screen, tuning_days, tuning_rows

ROOT = Path(__file__).resolve().parents[2]
MARK = "0.0707"
"""Units in three minutes, in the homes that are kept apart."""
SHOWN = ("0.0707", "70.7", "70.69", "1060.5", "1414", "239.77", "0.3131", "50.0909")
"""The mark as units, as Wh, as Wh in an hour with and without scaling, and what goes with it."""
APRIL = datetime(2020, 4, 1)
STAMPS = [
    f"{APRIL + timedelta(hours=hour, minutes=minute)}"
    for hour in range(365 * 24)
    for minute in range(0, 45, 3)
]
"""Three quarters of every hour of the year, which is just enough."""
NAMES: dict[str, tuple[City, Group]] = {
    "t1": ("Mathura", "test"),
    "t2": ("Mathura", "test"),
    "t3": ("Bareilly", "test"),
    "v1": ("Mathura", "validation"),
    "a1": ("Mathura", "tuning"),
    "a2": ("Bareilly", "tuning"),
}
HOMES = tuple(
    Home(home=f"home-{i:03}", city=city, group=group, hash=place(meter))
    for i, (meter, (city, group)) in enumerate(NAMES.items(), 1)
)
USABLE, NOTHING_USED, EMPTY, SHORT, TUNING, TUNING_SHORT = (home.home for home in HOMES)


def lines(meter: str, stamps: list[str], kwh: str) -> Iterator[str]:
    rest = f",{kwh},239.77,0.3131,50.0909,{meter}\r\n"
    return (stamp + rest for stamp in stamps)


def write(path: Path, *parts: Iterator[str]) -> Path:
    with path.open("w", newline="") as file:
        file.write(",".join(READINGS) + "\r\n")
        for part in parts:
            file.writelines(part)
    return path


LACKING = frozenset({"2020-09-14", "2020-09-15"})
"""Two days on which no tuning home in Mathura has a row. A home that is kept apart has one."""


@pytest.fixture(scope="module")
def files(tmp_path_factory: pytest.TempPathFactory) -> dict[Path, City]:
    folder = tmp_path_factory.mktemp("homes")
    there = [stamp for stamp in STAMPS if stamp[:10] not in LACKING]
    still = [stamp for stamp in there if not stamp.startswith("2020-05")]
    mathura = write(
        folder / "mathura.csv",
        lines("t1", there, MARK),
        lines("t2", still, MARK),
        lines("t2", [stamp for stamp in there if stamp.startswith("2020-05")], "0"),
        lines("v1", [*STAMPS[:5000], "2020-09-14 00:00:00"], MARK),
        lines("a1", there, "0.02"),
    )
    bareilly = write(folder / "bareilly.csv", lines("a2", STAMPS[:5000], "0.02"))
    return {mathura: "Mathura", bareilly: "Bareilly"}


@pytest.fixture
def few(tmp_path: Path) -> dict[Path, City]:
    """One test home and one tuning home, with an hour each."""
    path = write(
        tmp_path / "few.csv", lines("t1", STAMPS[:15], MARK), lines("a1", STAMPS[:15], "0.02")
    )
    return {path: "Mathura"}


def test_every_home_gets_two_verdicts_and_only_a_tuning_home_shows_more(
    files: dict[Path, City],
) -> None:
    found = screen(files, HOMES)
    gap, sparse = frozenset({LONG_GAP}), frozenset({FEW_HOURS, LONG_GAP})
    assert found.verdicts == {
        USABLE: Verdict(first=gap, now=frozenset()),
        NOTHING_USED: Verdict(first=gap | {NO_USE}, now=frozenset({NO_USE})),
        EMPTY: Verdict(first=sparse, now=sparse | {SOURCE_ENDS}),
        SHORT: Verdict(first=sparse, now=sparse),
        TUNING: Verdict(first=gap, now=frozenset()),
        TUNING_SHORT: Verdict(first=sparse, now=frozenset({SOURCE_ENDS})),
    }
    assert found.not_in_source["Mathura"] == {date(2020, 9, 14), date(2020, 9, 15)}
    assert min(found.not_in_source["Bareilly"]) == date(2020, 4, 15)
    assert set(found.loads) == {TUNING}
    assert found.loads[TUNING].load == (400,) * 365 * 24
    assert found.loads[TUNING].filled == 48


def test_only_the_rows_of_tuning_homes_can_be_had(few: dict[Path, City]) -> None:
    found = list(tuning_rows(few, HOMES))
    assert len(found) == 15
    assert {(home.home, row.kwh) for _, home, row in found} == {(TUNING, 0.02)}


REASON = "|".join((FEW_HOURS, LONG_GAP, NO_USE, NO_DONOR, SOURCE_ENDS))
VERDICT = f"(?:usable|(?:{REASON})(?:; (?:{REASON}))*)"


@pytest.fixture
def program(monkeypatch: pytest.MonkeyPatch, files: dict[Path, City]) -> None:
    monkeypatch.setattr(listing, "holding", lambda what, folder: files)
    monkeypatch.setattr(listing, "homes", lambda: HOMES)


def test_the_command_shows_a_verdict_for_each_home_and_no_more(
    program: None,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(tmp_path)
    found = CliRunner().invoke(cli.app, ["homes", "screen"])
    assert found.exit_code == 0, found.output
    shown = found.output + "".join(capfd.readouterr())
    assert screening.memory() < screening.MOST_MEMORY
    assert not [mark for mark in SHOWN if mark in shown]
    assert list(tmp_path.iterdir()) == []
    verdicts, rest = shown.split("\n\n", 1)
    for home, line in zip(HOMES, verdicts.splitlines(), strict=True):
        words = rf"{home.home}  {home.city} +{home.group} +{VERDICT}  now: {VERDICT}"
        assert re.fullmatch(words, line)
    assert {home.home for home in HOMES if home.home in rest} == {TUNING}


PLANT = """
import sys
from pathlib import Path
from batteryornot import cli, listing, screening
from batteryornot.listing import Home
from batteryornot.real_homes import by_both_rules

homes = tuple(Home.model_validate_json(line) for line in sys.argv[2:])
listing.holding = lambda what, folder: {{Path(sys.argv[1]): "Mathura"}}
listing.homes = lambda: homes

def planted(readings, not_in_source):
    readings = list(readings)
    value = readings[0].wh if readings else 0
    if 70 < value < 71:  # Only the homes that are kept apart use that much.
        {leak}
    return by_both_rules(readings, not_in_source)

screening.by_both_rules = planted
cli.app(["homes", "screen"])
"""
LEAKS = {
    "print": "print(value)",
    "error output": "print(readings, file=sys.stderr)",
    "warning": "import warnings; warnings.warn(f'{value}')",
    "log": "import logging; logging.warning('%s', value)",
    "message of an error": "raise ValueError(f'{value}')",
    "error of the reader": "raise RuntimeError(readings[0]) from ValueError(value)",
    "message of an exit": "sys.exit(f'{value}')",
    "print that ignores the refusal": "exec('try: print(value)\\nexcept Exception: pass')",
}


@pytest.mark.parametrize("leak", LEAKS.values(), ids=LEAKS.keys())
def test_a_planted_print_of_a_test_homes_value_is_caught(few: dict[Path, City], leak: str) -> None:
    """The real program runs in a process of its own, so that everything it shows is seen."""
    [path] = few
    homes = [home.model_dump_json() for home in HOMES]
    command = [sys.executable, "-c", PLANT.format(leak=leak), str(path), *homes]
    found = subprocess.run(command, capture_output=True, text=True, timeout=120)
    shown = found.stdout + found.stderr
    assert found.returncode == 1, shown
    assert "while homes that are kept apart were open" in shown
    assert not [mark for mark in SHOWN if mark in shown]


def test_the_planted_program_works_without_a_leak(few: dict[Path, City]) -> None:
    [path] = few
    homes = [home.model_dump_json() for home in HOMES]
    command = [sys.executable, "-c", PLANT.format(leak="pass"), str(path), *homes]
    found = subprocess.run(command, capture_output=True, text=True, timeout=120)
    assert found.returncode == 0, found.stderr
    assert USABLE in found.stdout


def test_a_reason_that_is_not_one_of_the_rules_is_not_handed_on(
    few: dict[Path, City], monkeypatch: pytest.MonkeyPatch
) -> None:
    wrong = Dropped(frozenset({f"used {MARK}"}))
    monkeypatch.setattr(screening, "by_both_rules", lambda readings, lacking: (wrong, wrong))
    with pytest.raises(Refused) as caught:
        screen(few, HOMES)
    assert MARK not in str(caught.value)


def test_a_fault_in_a_file_is_named_by_its_line_and_not_shown(tmp_path: Path) -> None:
    path = write(tmp_path / "few.csv", lines("t1", ["2020-04-01"], MARK))
    with pytest.raises(Refused, match=r"few\.csv, line 2") as caught:
        screen({path: "Mathura"}, HOMES)
    assert MARK not in str(caught.value)


@pytest.mark.parametrize("use", [screen, lambda *a: list(tuning_rows(*a))])
def test_a_meter_that_is_not_in_the_list_is_refused(tmp_path: Path, use: object) -> None:
    path = write(tmp_path / "few.csv", lines("x9", STAMPS[:15], MARK))
    with pytest.raises(Refused, match="not in the list") as caught:
        use({path: "Mathura"}, HOMES)  # type: ignore[operator]
    assert "x9" not in str(caught.value)


def test_a_meter_in_the_wrong_city_is_refused(few: dict[Path, City]) -> None:
    [path] = few
    with pytest.raises(Refused, match="another city"):
        screen({path: "Bareilly"}, HOMES)


def test_it_stops_by_itself_when_it_needs_too_much_memory(
    few: dict[Path, City], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(screening, "memory", lambda: screening.MOST_MEMORY + 1)
    with pytest.raises(Refused, match="memory"):
        screen(few, HOMES)


def test_packing_a_reading_changes_nothing() -> None:
    start = datetime(2020, 4, 1, 5, 57, tzinfo=INDIA)
    different = [
        Reading(start, 3, 70.7),
        Reading(start, 3, 70.7),
        Reading(start, 2, None, None),
        Reading(start + timedelta(days=364), 1, 0.0, supply=False),
        Reading(start - timedelta(days=400), 3, -1.0),
    ]
    packed = screening.Packed()
    for one in different:
        packed.add(one)
    assert list(packed) == different
    assert packed.days() == {date(2020, 4, 1), date(2021, 3, 31), date(2019, 2, 26)}


def test_a_packed_reading_takes_few_bytes() -> None:
    """There are 21 million readings, so as objects they would not fit."""
    packed = screening.Packed()
    for one in range(10_000):
        packed.add(Reading(datetime(2020, 4, 1, one % 24, tzinfo=INDIA), 3, 70.7))
    assert sum(sys.getsizeof(column) for column in vars(packed).values()) < 25 * 10_000


def test_only_the_days_of_tuning_homes_can_be_had(tmp_path: Path) -> None:
    path = tmp_path / "days.csv"
    lines = [",".join(DAYS), "t1,2020-04-01,0.0707", "a1,2020-04-01,2.5", "v1,2020-04-01,0.0707"]
    path.write_text("\n".join([*lines, ""]))
    [(home, day)] = tuning_days({path: "Mathura"}, HOMES)
    assert (home.home, day.kwh) == (TUNING, 2.5)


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
    "screening": {"Screened", "Verdict", "screen", "tuning_rows", "tuning_days"},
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
