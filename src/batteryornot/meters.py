"""Read the files of the smart meters. Which homes count is decided in real_homes.py.

A row may belong to a home that is kept apart until the end, so no message here says what is in one.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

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
