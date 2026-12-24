"""Forecasts beyond `planner.SameAsYesterday`. Each gives one expected course of the days ahead,
so the planner takes them as they are.

`SimilarDays` is the second version. `AverageOfPastDays` was built first, by mistake: it averages
every day since the start, so summer is still in it in winter. It is kept only so that the records
made with it can be explained. It is in no comparison.
"""

from collections import deque
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta
from statistics import fmean

from batteryornot.sim import CAR_W, View
from batteryornot.steps import Ahead, CarStay


class AverageOfPastDays:
    """Expects each later day to be the average, slot by slot, of the days seen so far, with the
    car stay repeated at the average need of the stays seen.
    """

    def __init__(self) -> None:
        self._load: dict[tuple[int, int], list[float]] = {}
        self._solar: dict[tuple[int, int], list[float]] = {}
        self._stays: list[tuple[datetime, datetime, float]] = []
        self._last_leave: datetime | None = None

    def see(self, view: View) -> None:
        key = (view.now.hour, view.now.minute)
        self._load.setdefault(key, []).append(view.load_wh / 1000)
        self._solar.setdefault(key, []).append(view.solar_wh / 1000)
        if view.car and view.car.leaves != self._last_leave:
            self._last_leave = view.car.leaves
            self._stays.append((view.now, view.car.leaves, view.car.need_wh / 1000))

    def ahead(self, view: View, until: datetime) -> tuple[list[Ahead], list[CarStay]]:
        length = timedelta(minutes=view.minutes)
        steps = []
        at = first = view.now + length
        while at < until:
            key = (at.hour, at.minute)
            seen = self._load.get(key)
            load = fmean(seen) if seen else view.load_wh / 1000
            sun = self._solar.get(key)
            solar = fmean(sun) if sun else 0.0
            steps.append(Ahead(at, view.minutes, load, solar))
            at += length
        stays: list[CarStay] = []
        if self._stays and view.now - self._stays[-1][0] <= timedelta(days=2):
            arrive, leave, _ = self._stays[-1]
            need = fmean(need for _, _, need in self._stays)
            while arrive < until:
                arrive, leave = arrive + timedelta(days=1), leave + timedelta(days=1)
                if first <= arrive < until:
                    stays.append(
                        CarStay((arrive - first) // length, (leave - first) // length, need)
                    )
        return steps, _apart(stays)


DAYS = 7
"""Each weekday once, and all in season. What "similar" days are is our choice. It isn't tuned."""
DAY = timedelta(days=1)
HOUR = timedelta(hours=1)


@dataclass
class _Seen:
    """One day: load and sun in kWh by time, and the stays that began on it."""

    day: date
    load: dict[time, float] = field(default_factory=dict)
    solar: dict[time, float] = field(default_factory=dict)
    stays: list[tuple[datetime, datetime, float]] = field(default_factory=list)
    """Arrival, departure and need, all known when the car is plugged in."""


class SimilarDays:
    """Expects each later day to be the average of the last seven complete days, slot by slot.

    A day is complete when it is over and every slot of it was seen. With fewer than seven, those
    there are count. With none, the present load goes on, with no sun and no car.

    One car stay is expected each day if any began in those days, at their average arrival, length
    and need, to the nearest step. Today is in no average. It only tells whether a car has come
    today, and then no other is expected today. None is expected before a plugged-in car leaves.
    """

    def __init__(self) -> None:
        self._days: deque[_Seen] = deque(maxlen=DAYS)
        self._today: _Seen | None = None
        self._leaves: datetime | None = None
        """When the latest car leaves."""

    def see(self, view: View) -> None:
        today = view.now.date()
        if self._today is None or self._today.day != today:
            if self._today and len(self._today.load) * timedelta(minutes=view.minutes) == DAY:
                self._days.append(self._today)
            self._today = _Seen(today)
        self._today.load[view.now.time()] = view.load_wh / 1000
        self._today.solar[view.now.time()] = view.solar_wh / 1000
        if view.car and self._leaves != view.car.leaves:
            self._leaves = view.car.leaves
            self._today.stays.append((view.now, self._leaves, view.car.need_wh / 1000))

    def ahead(self, view: View, until: datetime) -> tuple[list[Ahead], list[CarStay]]:
        length = timedelta(minutes=view.minutes)
        slots = {
            slot: (
                fmean(d.load[slot] for d in self._days),
                fmean(d.solar[slot] for d in self._days),
            )
            for slot in (self._days[0].load if self._days else ())
        }
        steps = []
        at = view.now + length
        while at < until:
            steps.append(Ahead(at, view.minutes, *slots.get(at.time(), (view.load_wh / 1000, 0.0))))
            at += length
        return steps, self._stays(view.now, length, until)

    def _stays(self, now: datetime, length: timedelta, until: datetime) -> list[CarStay]:
        seen = [stay for day in self._days for stay in day.stays]
        if not seen or not self._today or not self._leaves:
            return []
        # Arrivals are averaged as distances from the latest one, so 23:00 and 01:00 give midnight.
        latest = seen[-1][0]
        half = DAY / 2
        apart = [(arrive - latest + half) % DAY - half for arrive, _, _ in seen]
        mean = latest + sum(apart, timedelta()) / len(seen)
        # Rounded once, on the clock, so that the hour at which it is asked changes nothing.
        midnight = datetime.combine(mean.date(), time())
        arrive = midnight + _steps(mean - midnight, length) * length
        lasts = sum((leave - came for came, leave, _ in seen), timedelta()) / len(seen)
        count = max(_steps(min(lasts, DAY), length), 1)
        # Rounding may shorten a stay, so the need is held to what the charger can give in it.
        need = min(fmean(need for _, _, need in seen), CAR_W / 1000 * (count * length / HOUR))
        first = now + length
        stays = []
        while arrive < until:
            another = arrive.date() == self._today.day and self._today.stays
            if arrive >= max(first, self._leaves) and not another:
                start = (arrive - first) // length
                stays.append(CarStay(start, start + count, need))
            arrive += DAY
        return stays


def _steps(span: timedelta, length: timedelta) -> int:
    """To the nearest step, and up from the middle."""
    return (2 * span + length) // (2 * length)


def _apart(stays: list[CarStay]) -> list[CarStay]:
    """Stays longer than a day would overlap when repeated, so each ends where the next starts."""
    starts = [stay.arrive for stay in stays[1:]]
    ends = [*map(min, (stay.leave for stay in stays), starts), *(s.leave for s in stays[-1:])]
    return [replace(stay, leave=end) for stay, end in zip(stays, ends, strict=True)]
