"""Which real homes are good enough to use, and which group each of them is in.

The groups are made from the full list of meters, before any reading is looked at. The rest is
settled before any rule or planner runs on a real home. A home is judged by the quality of its
readings and never by what it uses or could save. Reading the files is not part of this.
"""

import math
from calendar import monthrange
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence, Set
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from itertools import groupby
from typing import Self

MONTHS = tuple((2020, month) for month in range(4, 13)) + tuple((2021, m) for m in range(1, 4))
"""April 2020 to March 2021, the only whole settlement year in the data. It is a Covid year."""
GOOD_MINUTES = 45
"""An hour is good if this many of its minutes have a good reading."""
GOOD_PERCENT = 90
"""A month needs this share of good hours."""
LONGEST_GAP = 24
"""Whole clock hours in a row that aren't good. Hours before or after the year don't count."""
DONOR_DAYS = 14
"""How far away the day may be that a bad hour is filled from. Set without seeing the data."""
SALT = "battery-or-not, real homes, 2026-12-24"
"""Chosen before any file was opened. Changing it would move homes between the groups."""
ENOUGH_HOMES = 30

FEW_HOURS = "too few good hours in a month"
LONG_GAP = "a gap of more than a day"
NO_USE = "a month without any use: a dead meter, or an empty home"
NO_DONOR = "an hour that no day within 14 days can fill"

HOUR = timedelta(hours=1)
INDIA = timezone(timedelta(hours=5, minutes=30))
Month = tuple[int, int]


@dataclass(frozen=True)
class Reading:
    start: datetime
    """In Indian time, and marked so. Whoever reads a file must find out which time it is in."""
    minutes: int
    wh: float | None
    """Energy used. None if the meter gave no value."""
    supply: bool | None = True
    """False in a power cut. None if it wasn't recorded."""

    def __post_init__(self) -> None:
        if self.start.utcoffset() != INDIA.utcoffset(None):
            raise ValueError("a reading must be marked as Indian time")
        end = self.start.minute + self.minutes
        if self.start.second or self.start.microsecond or self.minutes <= 0 or end > 60:
            raise ValueError("a reading must be whole minutes within one hour")

    @property
    def good(self) -> bool:
        """In a power cut a home uses nothing, so no value is fine there and use is a fault."""
        if self.supply is False:
            return not self.wh
        return self.wh is not None and math.isfinite(self.wh) and self.wh >= 0


@dataclass(frozen=True)
class _Hour:
    good: bool = False
    cut: bool = False
    """The supply was off for more than half of the minutes that count: the good ones, or in a bad
    hour those with a record of the supply.
    """
    wh: float = 0.0
    """Use in the good minutes, scaled up to an hour if some are missing. In a cut it isn't scaled:
    little use is real there.
    """
    off: int = 0
    """Minutes recorded as off, with a good value or not."""
    unknown: int = 60
    """Minutes without a record of the supply."""


def _hour(readings: Iterable[Reading]) -> _Hour:
    claims = [0] * 60
    owner: list[Reading | None] = [None] * 60
    for one in readings:
        for minute in range(one.start.minute, one.start.minute + one.minutes):
            claims[minute] += 1
            owner[minute] = one
    clear = [one for one, count in zip(owner, claims, strict=True) if one and count == 1]
    fine = [one for one in clear if one.good]
    good = len(fine) >= GOOD_MINUTES
    known = [one for one in clear if one.supply is not None]
    counted = fine if good else known
    cut = 2 * sum(one.supply is False for one in counted) > len(counted)
    wh = sum((one.wh or 0.0) / one.minutes for one in fine)
    if good and not cut:
        wh *= 60 / len(fine)
    off = sum(one.supply is False for one in known)
    return _Hour(good, cut, wh, off, 60 - len(known))


def _hours(readings: Iterable[Reading]) -> list[_Hour]:
    """Every hour of the year. A reading that came twice counts once. Minutes that two different
    readings claim don't count, for the supply either.
    """
    first = datetime(*MONTHS[0], 1, tzinfo=INDIA)
    last = datetime(*MONTHS[-1], monthrange(*MONTHS[-1])[1], tzinfo=INDIA) + 24 * HOUR
    found: defaultdict[int, set[Reading]] = defaultdict(set)
    for one in readings:
        if first <= one.start < last:
            found[(one.start - first) // HOUR].add(one)
    return [_hour(found.get(i, ())) for i in range((last - first) // HOUR)]


def _faults(hours: Sequence[_Hour]) -> dict[Month, set[str]]:
    """What is wrong with each month. A gap counts in every month that it touches."""
    first = datetime(*MONTHS[0], 1)
    months = [((at := first + HOUR * i).year, at.month) for i in range(len(hours))]
    faults: dict[Month, set[str]] = {month: set() for month in MONTHS}
    used: Counter[Month] = Counter()
    seen: Counter[Month] = Counter()
    for month, hour in zip(months, hours, strict=True):
        seen[month] += hour.good
        used[month] += hour.wh > 0
    for good, run in groupby(zip(months, hours, strict=True), key=lambda pair: pair[1].good):
        touched = [month for month, _ in run]
        if not good and len(touched) > LONGEST_GAP:
            for month in set(touched):
                faults[month].add(LONG_GAP)
    for month in MONTHS:
        if seen[month] * 100 < GOOD_PERCENT * 24 * monthrange(*month)[1]:
            faults[month].add(FEW_HOURS)
        elif not used[month]:
            faults[month].add(NO_USE)
    return faults


def usable_months(readings: Iterable[Reading]) -> set[Month]:
    """The months of the year that are good enough to be used.

    A month needs nine good hours in ten, no gap of more than a day, and some use, because a month
    without any looks the same as a dead meter.
    """
    return {month for month, wrong in _faults(_hours(readings)).items() if not wrong}


@dataclass(frozen=True)
class HomeLoad:
    """A usable home's year, hour by hour. The counts are to be shown beside its results."""

    load: tuple[int, ...]
    """Wh. In a power cut it is what the home got and not what it wanted."""
    grid: tuple[bool, ...]
    filled: int
    """Bad hours, filled from other days."""
    farthest_donor: int
    """The most days between a filled hour and one that it was filled from. 0 if none was filled."""
    assumed_on: int
    """Minutes without a record of the supply in hours that count as on. Cuts can hide there."""
    off_ignored: int
    """Minutes recorded as off in hours that count as on."""
    on_lost: int
    """Minutes not recorded as off in hours that count as cut."""

    @property
    def filled_share(self) -> float:
        return self.filled / len(self.load)


@dataclass(frozen=True)
class Dropped:
    reasons: frozenset[str]


def _donors(hours: Sequence[_Hour], at: int) -> list[int]:
    """The same time of day on the nearest day before and the nearest day after on which that hour
    was good and not cut, if they are near enough. A filled hour is never copied.
    """
    days = range(24, 24 * DONOR_DAYS + 1, 24)
    sides = ([at - away for away in days], [at + away for away in days])
    nearest = (
        next((i for i in s if 0 <= i < len(hours) and hours[i].good and not hours[i].cut), None)
        for s in sides
    )
    return [i for i in nearest if i is not None]


def home_load(readings: Iterable[Reading]) -> HomeLoad | Dropped:
    """The home's year, or why it can't be used. Nothing but its own readings is looked at.

    A bad hour gets the average of its donors, so it carries a little of a later day. With a donor
    on one side only, that one is copied. With none the home is dropped.
    """
    hours = _hours(readings)
    reasons = {reason for wrong in _faults(hours).values() for reason in wrong}
    if reasons:
        return Dropped(frozenset(reasons))
    load, farthest = [], 0
    for at, hour in enumerate(hours):
        donors = [at] if hour.good else _donors(hours, at)
        if not donors:
            return Dropped(frozenset({NO_DONOR}))
        load.append(round(sum(hours[i].wh for i in donors) / len(donors)))
        farthest = max(farthest, *(abs(i - at) // 24 for i in donors))
    return HomeLoad(
        tuple(load),
        tuple(not hour.cut for hour in hours),
        filled=sum(not hour.good for hour in hours),
        farthest_donor=farthest,
        assumed_on=sum(hour.unknown for hour in hours if not hour.cut),
        off_ignored=sum(hour.off for hour in hours if not hour.cut),
        on_lost=sum(60 - hour.off for hour in hours if hour.cut),
    )


def is_usable_home(readings: Iterable[Reading]) -> bool:
    """A yearly bill needs every month, and a missing one is never made up."""
    return isinstance(home_load(readings), HomeLoad)


def dropped_by_reason(homes: Iterable[HomeLoad | Dropped]) -> Counter[str]:
    """How many homes each reason dropped. A home with two reasons is in both."""
    return Counter(reason for home in homes if isinstance(home, Dropped) for reason in home.reasons)


@dataclass(frozen=True)
class Groups:
    """Homes by meter. Each group is in hash order within its city.

    `groups` puts every listed meter in one. `only` leaves the usable ones, and moves none.
    """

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
        return len(self.tuning + self.validation + self.test) < ENOUGH_HOMES

    def only(self, usable: Set[str]) -> Self:
        """The groups without the homes that can't be used. No other home changes its group."""
        if not usable <= self.names.keys():
            raise ValueError("a home is not in the list that the groups were made from")

        def keep(homes: tuple[str, ...]) -> tuple[str, ...]:
            return tuple(home for home in homes if home in usable)

        return replace(
            self,
            tuning=keep(self.tuning),
            validation=keep(self.validation),
            test=keep(self.test),
        )


def groups(cities: Mapping[str, str]) -> Groups:
    """Share all listed meters out within each city: 60% tuning, 20% validation and 20% test.

    It must be given every meter in the files, before any is screened. A fifth is rounded to the
    nearest whole number, so a city with one or two meters has them all in tuning.
    """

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
