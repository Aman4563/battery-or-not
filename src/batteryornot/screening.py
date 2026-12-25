"""Open the readings of real homes, and show nothing of the homes that are kept apart.

This is the only code that opens the readings. For now only those of the tuning homes leave it.
"""

from collections.abc import Callable, Iterable, Iterator, Mapping
from functools import cache
from pathlib import Path

from batteryornot.listing import City, Group, Home, place
from batteryornot.meters import Day, Refused, Row, days, rows

OPEN: frozenset[Group] = frozenset({"tuning"})
"""The only homes whose readings may be looked at."""


def _finder(homes: Iterable[Home], path: Path, city: City) -> Callable[[str], Home]:
    """Finds the listed home of a meter in this file."""
    listed = {home.hash: home for home in homes}

    @cache
    def find(meter: str) -> Home:
        home = listed.get(place(meter))
        if home is None:
            raise Refused(f"{path.name}: a meter is not in the list")
        if home.city != city:
            raise Refused(f"{path.name}: a meter is in another city than in the list")
        return home

    return find


def tuning_rows(
    files: Mapping[Path, City], homes: Iterable[Home]
) -> Iterator[tuple[Path, Home, Row]]:
    """The rows of the tuning homes as they stand in the files. This is for finding out what the
    columns mean. Rows of other homes are passed over.
    """
    listed = tuple(homes)
    for path, city in files.items():
        find = _finder(listed, path, city)
        for row in rows(path):
            if (home := find(row.meter)).group in OPEN:
                yield path, home, row


def tuning_days(files: Mapping[Path, City], homes: Iterable[Home]) -> Iterator[tuple[Home, Day]]:
    """The source's own daily sums of the tuning homes, to check the reading of the rows against."""
    listed = tuple(homes)
    for path, city in files.items():
        find = _finder(listed, path, city)
        for day in days(path):
            if (home := find(day.meter)).group in OPEN:
                yield home, day
