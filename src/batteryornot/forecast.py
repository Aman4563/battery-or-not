"""Forecast versions beyond the naive one.

The planner takes a forecast (the `Forecast` protocol in `planner.py`): `see` is called at every
step, and `ahead` returns the steps expected up to a horizon, with the car stays. Version 1,
`SameAsYesterday`, lives in `planner.py`. This module holds the later versions.

Version 2, `AverageOfPastDays`, expects each later day to be the average of the days seen so far,
slot by slot. It is a single trajectory the existing deterministic planner consumes, so it needs
no change to the planner.

Version 3 of the design (about ten possible days solved together with one shared first step) is a
stochastic, multi-scenario solve. The planner solves one deterministic forecast, so v3 would need
a change to the solver; it is left as the design's open proposal and is not built here.
"""

from dataclasses import replace
from datetime import datetime, timedelta
from statistics import fmean

from batteryornot.sim import View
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


def _apart(stays: list[CarStay]) -> list[CarStay]:
    """Stays longer than a day would overlap when repeated, so each ends where the next starts."""
    starts = [stay.arrive for stay in stays[1:]]
    ends = [*map(min, (stay.leave for stay in stays), starts), *(s.leave for s in stays[-1:])]
    return [replace(stay, leave=end) for stay, end in zip(stays, ends, strict=True)]
