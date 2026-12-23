"""A year in one home: what it uses, the sun it gets, and when its car is plugged in."""

import math
import random
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from itertools import pairwise

from batteryornot.solar import Hour, Place, output

DAY_HOURS = 24


@dataclass(frozen=True)
class Session:
    """One stay of the car. Steps count from the start of the year; leave is the first step away."""

    arrive: int
    leave: int
    need_wh: int

    def __post_init__(self) -> None:
        if not 0 <= self.arrive < self.leave or self.need_wh < 0:
            raise ValueError("a car session must end after it starts")


@dataclass(frozen=True)
class HomeYear:
    id: str
    start: datetime
    """Local time, at the start of a month."""
    minutes: int
    load: tuple[int, ...]
    """Wh used in each step, without the car."""
    sun: tuple[int, ...]
    """Wh made in each step by a plant of 1 kW."""
    cars: tuple[Session, ...]
    grid: tuple[bool, ...]
    """False in a step with a power cut."""
    simulated: tuple[str, ...]
    """The parts that are made up and not measured. Anything shown to a reader must say so."""

    def __post_init__(self) -> None:
        if not len(self.load) == len(self.sun) == len(self.grid):
            raise ValueError("every series needs the same number of steps")
        if self.minutes <= 0 or 60 % self.minutes:
            raise ValueError("steps must divide an hour evenly")
        ends = [0, *(car.leave for car in self.cars)]
        if any(car.arrive < end for car, end in zip(self.cars, ends, strict=False)):
            raise ValueError("car sessions overlap or are out of order")
        if self.cars and self.cars[-1].leave > len(self.load):
            raise ValueError("a car session runs past the end")


@dataclass(frozen=True)
class Battery:
    capacity_wh: int
    """Usable energy."""
    power_w: int
    keep_wh: int = 0
    """Held back for power cuts."""
    into: int = 950
    out_of: int = 950
    """Energy kept on the way in and on the way out, in parts per thousand."""

    def __post_init__(self) -> None:
        if not 0 <= self.keep_wh <= self.capacity_wh or self.power_w < 0:
            raise ValueError("bad battery size")
        if not (0 < self.into <= 1000 and 0 < self.out_of <= 1000):
            raise ValueError("a battery can't give back more than it took")


NO_BATTERY = Battery(0, 0)


def local_hours(utc: Sequence[int], offset_minutes: int) -> list[int]:
    """Hourly amounts that start on UTC hours, as amounts for whole local hours.

    India is 5 hours 30 minutes ahead, so each local hour takes half of two UTC hours. The first
    local hour returned contains the first UTC instant that begins a local hour.
    """
    late = -offset_minutes % 60
    if not late:
        return list(utc)
    # Running totals, so that no energy is lost to rounding.
    total, marks = 0, []
    for amount in utc:
        marks.append(total + amount * late // 60)
        total += amount
    return [b - a for a, b in pairwise(marks)]


INDIA = 330


def sun_year(
    place: Place, weather: Sequence[Hour], first: date
) -> tuple[tuple[int, ...], list[float]]:
    """Wh for each local hour of the year from first, for 1 kW, and the air temperature."""
    hours = (first.replace(year=first.year + 1) - first).days * DAY_HOURS
    begin = datetime(first.year, first.month, first.day, tzinfo=UTC) - timedelta(minutes=INDIA)
    skip = next(i for i, hour in enumerate(weather) if hour.start + timedelta(hours=1) > begin)
    used = weather[skip : skip + hours + 1]
    if len(used) != hours + 1 or used[0].start > begin:
        raise ValueError(f"the weather does not cover the year from {first}")
    made = local_hours(output(place, used, 1000), INDIA)
    return tuple(made), [(a.air + b.air) / 2 for a, b in pairwise(used)]


SIMULATED = ("household use", "car sessions")


def simulated_home(name: str, start: date, sun: Sequence[int], air: Sequence[float]) -> HomeYear:
    """A made-up home under real sun. It is for building and testing, not for results.

    Use has a morning and an evening peak, and cooling that grows with the outdoor temperature.
    The car comes home on most evenings and leaves in the morning.
    """
    rng = random.Random(f"home {name}")  # noqa: S311
    size = rng.uniform(0.6, 1.6)
    cooling = rng.uniform(0, 90)
    evening = rng.uniform(19, 22)
    load, cars = [], []
    for day in range(len(sun) // DAY_HOURS):
        mood = size * rng.lognormvariate(0, 0.2)
        for hour in range(DAY_HOURS):
            watts = 180 + 180 * _bump(hour, 7, 1.5) + 480 * _bump(hour, evening, 2.2)
            watts += cooling * max(air[day * DAY_HOURS + hour] - 27, 0)
            load.append(round(watts * mood * rng.lognormvariate(0, 0.25)))
        if rng.random() < 0.8:
            arrive = day * DAY_HOURS + rng.choice((17, 18, 18, 19, 20, 21))
            leave = (day + 1) * DAY_HOURS + rng.choice((6, 7, 7, 8, 9))
            if leave <= len(sun):
                cars.append(Session(arrive, leave, round(rng.uniform(2000, 12_000))))
    return HomeYear(
        id=name,
        start=datetime(start.year, start.month, start.day),
        minutes=60,
        load=tuple(load),
        sun=tuple(sun),
        cars=tuple(cars),
        grid=(True,) * len(load),
        simulated=SIMULATED,
    )


def _bump(hour: int, at: float, width: float) -> float:
    away = min(abs(hour - at), DAY_HOURS - abs(hour - at))
    return math.exp(-((away / width) ** 2))
