"""Which real homes are good enough to use, and which group each of them is in.

Both are settled before any rule or planner runs on a real home. A home is judged by the quality of
its readings and never by what it uses or could save. Reading the files is not part of this.
"""

import math
from calendar import monthrange
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from hashlib import sha256
from itertools import groupby

MONTHS = tuple((2020, month) for month in range(4, 13)) + tuple((2021, m) for m in range(1, 4))
"""April 2020 to March 2021, the only whole settlement year in the data. It is a Covid year."""
GOOD_MINUTES = 45
"""An hour is good if this many of its minutes have a good reading."""
GOOD_PERCENT = 90
"""A month needs this share of good hours."""
LONGEST_GAP = 24
"""Hours without a good one that a month may have in a row."""
SALT = "battery-or-not, real homes, 2026-12-24"
"""Chosen before any file was opened. Changing it would move homes between the groups."""
ENOUGH_HOMES = 30

HOUR = timedelta(hours=1)
Month = tuple[int, int]


@dataclass(frozen=True)
class Reading:
    start: datetime
    """Local time."""
    minutes: int
    wh: float | None
    """Energy used. None if the meter gave no value."""
    supply: bool = True
    """False in a power cut."""

    def __post_init__(self) -> None:
        end = self.start.minute + self.minutes
        if self.start.second or self.start.microsecond or self.minutes <= 0 or end > 60:
            raise ValueError("a reading must be whole minutes within one hour")

    @property
    def good(self) -> bool:
        """In a power cut a home uses nothing, so no value is fine there and use is a fault."""
        if not self.supply:
            return not self.wh
        return self.wh is not None and math.isfinite(self.wh) and self.wh >= 0


def usable_months(readings: Iterable[Reading]) -> set[Month]:
    """The months of the year that are good enough to be used.

    A month needs nine good hours in ten, no gap of more than a day, and some use, because a month
    without any looks the same as a dead meter. A gap counts in every month that it touches. A
    reading that came twice counts once. Minutes that two different readings claim are not good.
    """
    first = datetime(*MONTHS[0], 1)
    last = datetime(*MONTHS[-1], monthrange(*MONTHS[-1])[1]) + 24 * HOUR
    claims: Counter[datetime] = Counter()
    fine: set[datetime] = set()
    used: Counter[Month] = Counter()
    for one in {r for r in readings if first <= r.start < last}:
        minutes = [one.start + timedelta(minutes=i) for i in range(one.minutes)]
        claims.update(minutes)
        if one.good:
            fine.update(minutes)
            used[one.start.year, one.start.month] += bool(one.wh)
    good = Counter(at.replace(minute=0) for at in fine if claims[at] == 1)

    hours = [first + HOUR * i for i in range((last - first) // HOUR)]
    spoiled: set[Month] = set()
    seen: Counter[Month] = Counter()
    for is_good, run in groupby(hours, key=lambda hour: good[hour] >= GOOD_MINUTES):
        months = Counter((hour.year, hour.month) for hour in run)
        if is_good:
            seen.update(months)
        elif months.total() > LONGEST_GAP:
            spoiled.update(months)
    return {
        month
        for month in MONTHS
        if month not in spoiled
        and used[month]
        and seen[month] * 100 >= GOOD_PERCENT * 24 * monthrange(*month)[1]
    }


def is_usable_home(readings: Iterable[Reading]) -> bool:
    """A yearly bill needs every month, and a missing one is never made up."""
    return usable_months(readings) == set(MONTHS)


@dataclass(frozen=True)
class Groups:
    """Homes by meter. Each group is in hash order within its city."""

    tuning: tuple[str, ...]
    validation: tuple[str, ...]
    test: tuple[str, ...]
    names: Mapping[str, str]
    """The name that is shown instead of the meter's. It hides nothing from someone who has the
    public files and this code, since anyone must be able to make the groups again.
    """

    @property
    def case_studies(self) -> bool:
        """Too few homes for an interval, so each is reported as a case."""
        return len(self.names) < ENOUGH_HOMES


def groups(cities: Mapping[str, str]) -> Groups:
    """Share the usable homes out within each city: 60% tuning, 20% validation and 20% test."""

    def place(home: str) -> str:
        return sha256(f"{SALT}|{home}".encode()).hexdigest()

    tuning: list[str] = []
    validation: list[str] = []
    test: list[str] = []
    for city in sorted(set(cities.values())):
        homes = sorted((home for home in cities if cities[home] == city), key=place)
        fifth = round(len(homes) / 5)
        validation += homes[:fifth]
        test += homes[fifth : 2 * fifth]
        tuning += homes[2 * fifth :]
    names = {home: f"home-{i:03}" for i, home in enumerate(sorted(cities, key=place), 1)}
    return Groups(tuple(tuning), tuple(validation), tuple(test), names)
