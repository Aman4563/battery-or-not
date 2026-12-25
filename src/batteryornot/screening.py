"""Say which real homes can be used, and show nothing else of the homes that are kept apart.

This is the only code that opens the readings. What leaves it is two verdicts on every home, the
days that the source doesn't have, and the readings of the tuning homes. The rules themselves are in
real_homes.py.
"""

import io
import sys
from array import array
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from functools import cache
from math import isnan, nan
from pathlib import Path

from batteryornot.listing import City, Group, Home, place
from batteryornot.meters import Day, Refused, Row, days, read, rows
from batteryornot.real_homes import (
    FEW_HOURS,
    INDIA,
    LONG_GAP,
    NO_DONOR,
    NO_USE,
    SOURCE_ENDS,
    Dropped,
    HomeLoad,
    Reading,
    by_both_rules,
    days_not_in_source,
)

OPEN: frozenset[Group] = frozenset({"tuning"})
"""The only homes whose readings may be looked at."""
REASONS = frozenset({FEW_HOURS, LONG_GAP, NO_USE, NO_DONOR, SOURCE_ENDS})
MOST_MEMORY = 1_500_000_000
"""Bytes. Above this the program stops by itself."""
LOOK_EVERY = 100_000
"""Readings between two looks at the memory."""
MINUTE = timedelta(minutes=1)
DAY = 24 * 60
BEGIN = datetime(1970, 1, 1, tzinfo=INDIA)


def memory() -> int:
    """The most memory that this program has taken so far, in bytes."""
    import resource  # Windows doesn't have it, and the other commands must work there.

    most = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return most if sys.platform == "darwin" else most * 1024


class _Mute(io.TextIOBase):
    """Stands in for the program's output. A write is refused, and remembered if that is ignored."""

    tried = False

    def write(self, text: str, /) -> int:
        self.tried = True
        raise RuntimeError("nothing can be shown now")


@contextmanager
def silence() -> Iterator[None]:
    """While homes that are kept apart are open, nothing can be printed.

    Of an error only the kind gets out, because its text could hold a reading. The faults that this
    project names itself are safe to show.
    """
    mute = _Mute()
    kind = ""
    try:
        with redirect_stdout(mute), redirect_stderr(mute):
            yield
    except Refused:
        raise
    except BaseException as fault:  # The message of an exit would be shown as well.
        kind = type(fault).__name__
    if mute.tried:
        kind = "an attempt to print"
    if kind:
        raise Refused(f"stopped by {kind} while homes that are kept apart were open")


class Packed:
    """A home's readings, in 18 bytes each. As objects they need ten times as much."""

    def __init__(self) -> None:
        self._start = array("q")
        """Minutes since 1970 began in India."""
        self._minutes = array("b")
        self._wh = array("d")
        """Not a number where the meter gave no value."""
        self._supply = array("b")
        """-1 where it wasn't recorded."""

    def add(self, one: Reading) -> None:
        self._start.append((one.start - BEGIN) // MINUTE)
        self._minutes.append(one.minutes)
        self._wh.append(nan if one.wh is None else one.wh)
        self._supply.append(-1 if one.supply is None else one.supply)

    def __iter__(self) -> Iterator[Reading]:
        columns = zip(self._start, self._minutes, self._wh, self._supply, strict=True)
        for start, minutes, wh, supply in columns:
            yield Reading(
                BEGIN + start * MINUTE,
                minutes,
                None if isnan(wh) else wh,
                None if supply < 0 else bool(supply),
            )

    def days(self) -> set[date]:
        """The days on which there is a row, whatever is in it."""
        return {BEGIN.date() + timedelta(days=day) for day in {at // DAY for at in self._start}}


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


def _of_city(files: Mapping[Path, City], listed: tuple[Home, ...], city: City) -> dict[str, Packed]:
    """The readings of every home in one city. One city at a time saves memory."""
    packed = {home.home: Packed() for home in listed if home.city == city}
    for path in (path for path, its in files.items() if its == city):
        find = _finder(listed, path, city)
        for count, (meter, reading) in enumerate(read(path)):
            if count % LOOK_EVERY == 0 and memory() > MOST_MEMORY:
                raise Refused("this needs more memory than it may take")
            packed[find(meter).home].add(reading)
    return packed


@dataclass(frozen=True)
class Verdict:
    """Why a home can't be used. Nothing if it can."""

    first: frozenset[str]
    """By the rules as first written."""
    now: frozenset[str]
    """By the rules as changed for the days that the source doesn't have."""


@dataclass(frozen=True)
class Screened:
    verdicts: Mapping[str, Verdict]
    not_in_source: Mapping[City, frozenset[date]]
    loads: Mapping[str, HomeLoad]
    """The year of each tuning home that can be used by the changed rules. Of the homes that are
    kept apart there is nothing here.
    """


def _reasons(found: HomeLoad | Dropped) -> frozenset[str]:
    reasons = found.reasons if isinstance(found, Dropped) else frozenset[str]()
    if not reasons <= REASONS:
        raise Refused("a home was dropped for a reason that the rules don't have")
    return reasons


def screen(files: Mapping[Path, City], homes: Iterable[Home]) -> Screened:
    """Judge every home by both versions of the rules. No reading of a home that is kept apart gets
    out of here.
    """
    listed = tuple(homes)
    verdicts: dict[str, Verdict] = {}
    not_in_source: dict[City, frozenset[date]] = {}
    loads: dict[str, HomeLoad] = {}
    with silence():
        for city in sorted({home.city for home in listed}):
            here = [home for home in listed if home.city == city]
            packed = _of_city(files, listed, city)
            lacking = days_not_in_source(packed[h.home].days() for h in here if h.group in OPEN)
            not_in_source[city] = lacking
            for home in here:
                first, now = by_both_rules(packed.pop(home.home), lacking)
                verdicts[home.home] = Verdict(_reasons(first), _reasons(now))
                if home.group in OPEN and isinstance(now, HomeLoad):
                    loads[home.home] = now
    return Screened(dict(sorted(verdicts.items())), not_in_source, dict(sorted(loads.items())))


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
