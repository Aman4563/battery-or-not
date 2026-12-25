"""Read the files of the smart meters. Which homes count is decided in real_homes.py.

A row may belong to a home that is kept apart until the end, so no message here says what is in one.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, datetime, timezone
from math import isfinite
from pathlib import Path
from typing import NamedTuple

from batteryornot.real_homes import INDIA, Reading

READINGS = (
    "x_Timestamp",
    "t_kWh",
    "z_Avg Voltage (Volt)",
    "z_Avg Current (Amp)",
    "y_Freq (Hz)",
    "meter",
)
"""The columns of a file with a row for every three minutes."""
DAYS = ("meter", "Date", "t_kWh")
"""The columns of a file with a row for every day."""
MINUTES = 3
"""How long one row lasts."""
FILE_TIME: timezone | None = None
"""Which time the files are in. That isn't settled yet, so nothing can be read."""


class Refused(ValueError):
    """A fault that may be shown: its text never says what is in a row."""


def _lines(path: Path) -> Iterator[list[str] | None]:
    """The fields of each line, the header first. None for a line that can't be trusted.

    Nothing in these files is quoted, so a quotation mark is a fault. The last line must end like
    the others. If it doesn't, the file was cut off there, and even its last field may be short.
    """
    with path.open(encoding="utf-8", errors="replace", newline="\n") as file:
        for line in file:
            if line.endswith("\n") and '"' not in line:
                yield line[:-1].removesuffix("\r").split(",")
            else:
                yield None


@dataclass(frozen=True)
class Names:
    meters: frozenset[str]
    """Exactly as the file gives them."""
    left_out: int
    """Rows that aren't whole. A name there can't be trusted, and one more meter in the list would
    move homes between the groups.
    """


def names(path: Path) -> Names:
    """The meters in a file. Only the column with their names is looked at."""
    lines = _lines(path)
    first = next(lines, None)
    header = tuple(first) if first else ()
    if header not in (READINGS, DAYS):
        raise Refused(f"{path.name}: this header isn't known")
    at = header.index("meter")
    found: set[str] = set()
    left_out = 0
    for fields in lines:
        if not fields or len(fields) != len(header) or fields[at] in ("", "meter"):
            left_out += 1
        else:
            found.add(fields[at])
    return Names(frozenset(found), left_out)


def _whole(path: Path, columns: tuple[str, ...]) -> Iterator[tuple[int, list[str]]]:
    """The number of each line and its fields. A row that can't be placed stops the reading, because
    leaving it out in silence would hide a fault in the file or in this code.
    """
    lines = _lines(path)
    first = next(lines, None)
    if not first or tuple(first) != columns:
        raise Refused(f"{path.name}: this header isn't known")
    at = columns.index("meter")
    for number, fields in enumerate(lines, 2):
        if not fields or len(fields) != len(columns) or fields[at] in ("", "meter"):
            raise Refused(f"{path.name}, line {number}: this row isn't whole")
        yield number, fields


class Row(NamedTuple):
    """One row with readings, as it stands in the file. None where there is no number."""

    meter: str
    at: datetime
    """Without a time zone, because the files name none."""
    kwh: float | None
    volts: float | None
    amps: float | None
    hertz: float | None


def _number(text: str) -> float | None:
    try:
        value = float(text)
    except ValueError:
        return None
    return value if isfinite(value) else None


def _time(text: str) -> datetime | None:
    """Only times like 2020-05-01 00:03:00 are read. Anything else would be a guess."""
    try:
        at = datetime.fromisoformat(text)
    except ValueError:
        return None
    return at if len(text) == 19 and at.tzinfo is None else None


def rows(path: Path) -> Iterator[Row]:
    """The rows of a file with readings, in the file's order. Nothing is mended or left out.

    A value that isn't a number is no value.
    """
    for number, (time, *values, meter) in _whole(path, READINGS):
        at = _time(time)
        if at is None:
            raise Refused(f"{path.name}, line {number}: this time can't be read")
        yield Row(meter, at, *map(_number, values))


class Day(NamedTuple):
    """One row of a file with a sum for every day."""

    meter: str
    day: date
    kwh: float | None


def days(path: Path) -> Iterator[Day]:
    """The rows of a file with a sum for every day, read as strictly as the others."""
    for number, (meter, day, kwh) in _whole(path, DAYS):
        at = _time(f"{day} 00:00:00")
        if at is None:
            raise Refused(f"{path.name}, line {number}: this day can't be read")
        yield Day(meter, at.date(), _number(kwh))


def read(path: Path, zone: timezone | None = FILE_TIME) -> Iterator[tuple[str, Reading]]:
    """Each meter's name with a reading in Indian time, in the file's order.

    Rows that came twice, overlap or disagree are all handed on. The rules in real_homes.py decide
    what they are worth.
    """
    if zone is None:
        raise Refused("it isn't settled yet which time the files are in")
    for row in rows(path):
        start = row.at.replace(tzinfo=zone).astimezone(INDIA)
        wh = None if row.kwh is None else row.kwh * 1000
        supply = None if row.volts is None else row.volts > 0
        yield row.meter, Reading(start, MINUTES, wh, supply)
