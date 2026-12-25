"""Run a home through a year, one step at a time.

A controller sees only a View: the present step, the past, and what is known in advance. What it
asks for is applied within what the battery, the car and the grid can do. Any request that had to be
changed is counted.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from itertools import groupby
from typing import Protocol, overload

from batteryornot.bill import Choices, Home, YearBill, ceil, rounded, year
from batteryornot.home import Battery, HomeYear, Session
from batteryornot.meter import Readings, Step, read_meter
from batteryornot.tariff import SCALE, Tariff

CAR_W = 3300
"""A common home charger: 15 A at 220 V."""
MISSED_CAR_RATE = 25 * SCALE
"""Our assumption for what each kWh that the car misses costs, whatever the controller."""


@dataclass(frozen=True)
class CarView:
    need_wh: int
    """Still to charge. Known from the moment the car is plugged in."""
    leaves: datetime
    most_wh: int
    """The most it can take in this step."""
    must_wh: int
    """The least it must take in this step to be ready in time."""


@dataclass(frozen=True)
class Past:
    """One step that is over."""

    start: datetime
    load_wh: int
    solar_wh: int
    car_wh: int
    battery_wh: int
    imported_wh: int
    exported_wh: int
    grid: bool


class History(Sequence[Past]):
    """The steps that are over, to read only. They are not the objects that get billed."""

    def __init__(self, steps: list[Past]) -> None:
        self._steps = steps

    def __len__(self) -> int:
        return len(self._steps)

    @overload
    def __getitem__(self, index: int) -> Past: ...
    @overload
    def __getitem__(self, index: slice) -> tuple[Past, ...]: ...
    def __getitem__(self, index: int | slice) -> Past | tuple[Past, ...]:
        found = self._steps[index]
        return tuple(found) if isinstance(found, list) else found


@dataclass(frozen=True)
class View:
    """Everything a controller may know when it decides."""

    now: datetime
    minutes: int
    load_wh: int
    solar_wh: int
    grid: bool
    stored_wh: int
    charge_most_wh: int
    """The most the battery can take from the house in this step."""
    discharge_most_wh: int
    """The most the battery can give the house in this step."""
    capacity_wh: int
    into: int
    """How much of a charge the battery keeps, in parts per thousand."""
    car: CarView | None
    month_taken_wh: int
    """Taken from the grid this month, before this step. A home can read it off its meter."""
    month_sent_wh: int
    past: Sequence[Past]
    """The steps that are over. It grows as the simulation goes on."""


@dataclass(frozen=True)
class Action:
    battery_wh: int = 0
    """Above zero charges the battery and below zero discharges it, as seen by the house."""
    car_wh: int = 0


def whole(asked: float) -> int:
    """A request in whole Wh. A solver sends fractions. Something that is no amount is an error."""
    if not isinstance(asked, int | float) or not math.isfinite(asked):
        raise ValueError(f"a controller asked for {asked!r}")
    return round(asked)


class Controller(Protocol):
    def decide(self, view: View) -> Action: ...


@dataclass(frozen=True)
class Run:
    home: HomeYear
    steps: tuple[Past, ...]
    stored: tuple[int, ...]
    """Energy in the battery at the start of each step, and after the last one."""
    unserved: tuple[int, ...]
    wasted: tuple[int, ...]
    corrections: int
    """Steps in which a request was not carried out exactly as asked."""
    missed_car_wh: int
    """Energy the car still needed when it left."""

    @property
    def discharged_wh(self) -> int:
        return sum(-min(step.battery_wh, 0) for step in self.steps)

    def meter(self) -> list[Step]:
        """What the meters saw. Each step is netted as a whole, so long steps hide some traffic."""
        minutes = self.home.minutes
        return [
            Step(s.start, minutes, s.imported_wh, s.exported_wh, s.solar_wh - lost)
            for s, lost in zip(self.steps, self.wasted, strict=True)
        ]

    def months(self, tariff: Tariff) -> list[Readings]:
        """Readings by month."""
        by_month = groupby(self.meter(), key=lambda s: (s.start.year, s.start.month))
        return [read_meter(group, tariff) for _, group in by_month]


def charge_most(battery: Battery, stored: int, minutes: int) -> int:
    """Rounded up, since `after` rounds down: the last charge then fills it exactly."""
    room = ceil((battery.capacity_wh - stored) * 1000, battery.into)
    return min(battery.power_w * minutes // 60, room)


def discharge_most(battery: Battery, stored: int, minutes: int, *, keep: bool = True) -> int:
    free = max(stored - (battery.keep_wh if keep else 0), 0)
    return min(battery.power_w * minutes // 60, free * battery.out_of // 1000)


def after(battery: Battery, stored: int, moved: int) -> int:
    """Energy in the battery once a step's charge or discharge is done. Losses round against it."""
    if moved >= 0:
        return stored + moved * battery.into // 1000
    return stored - ceil(-moved * 1000, battery.out_of)


def clamp(value: int, low: int, high: int) -> int:
    return max(low, min(value, high))


def simulate(
    home: HomeYear,
    battery: Battery,
    solar_w: int,
    controller: Controller,
    *,
    stored: int = 0,
    taken: int = 0,
    sent: int = 0,
) -> Run:
    """The battery starts empty, and energy left in it at the end earns nothing.

    A controller that tries out what is ahead can start later: with energy `stored`, and with what
    the grid had `taken` and `sent` in the month before then.
    """
    minutes = home.minutes
    car_most = CAR_W * minutes // 60
    past: list[Past] = []
    shown: list[Past] = []
    history = History(shown)
    levels = [stored]
    unserved, wasted = [], []
    corrections = missed = need = 0
    waiting = list(reversed(home.cars))
    session: Session | None = None

    for index, (load, sun, grid) in enumerate(zip(home.load, home.sun, home.grid, strict=True)):
        if session and index == session.leave:
            missed += need
            session = None
        if waiting and waiting[-1].arrive == index:
            session = waiting.pop()
            need = session.need_wh
        now = home.start + timedelta(minutes=minutes * index)
        if now.day == 1 and now.hour == now.minute == 0:
            taken = sent = 0
        solar = sun * solar_w // 1000
        have = levels[-1]
        car = None
        most = must = 0
        if session:
            left = session.leave - index
            most = min(need, car_most)
            must = clamp(need - car_most * (left - 1), 0, most)
            leaves = now + timedelta(minutes=minutes * left)
            car = CarView(need, leaves, most, must)
        fill = charge_most(battery, have, minutes)
        give = discharge_most(battery, have, minutes)
        view = View(
            now,
            minutes,
            load,
            solar,
            grid,
            have,
            fill,
            give,
            battery.capacity_wh,
            battery.into,
            car,
            taken,
            sent,
            history,
        )
        asked = controller.decide(view)
        car_asked, battery_asked = whole(asked.car_wh), whole(asked.battery_wh)

        if grid:
            charged = clamp(car_asked, must, most)
            moved = clamp(battery_asked, -give, fill)
            net = load + charged + moved - solar
            imported, exported = max(net, 0), max(-net, 0)
            unserved.append(0)
            wasted.append(0)
        else:
            # In a cut the house runs on its battery. Without one, the solar plant shuts down too.
            charged = imported = exported = 0
            short = load - (solar if battery.capacity_wh else 0)
            give = discharge_most(battery, have, minutes, keep=False)
            moved = clamp(-short, -give, fill)
            unserved.append(max(short + moved, 0))
            wasted.append(max(-short - moved, 0) if battery.capacity_wh else solar)
        # In a cut nothing is asked of a controller, so asking for nothing is not a wrong request.
        corrections += Action(moved, charged) != asked and (grid or asked != Action())
        need -= charged
        taken, sent = taken + imported, sent + exported
        levels.append(after(battery, have, moved))
        step = Past(now, load, solar, charged, moved, imported, exported, grid)
        past.append(step)
        shown.append(replace(step))
    if session:
        missed += need
    return Run(
        home, tuple(past), tuple(levels), tuple(unserved), tuple(wasted), corrections, missed
    )


@dataclass(frozen=True)
class Score:
    bill: YearBill
    wear_paise: int
    missed_car_paise: int
    """The energy that the car missed, at `MISSED_CAR_RATE`."""

    @property
    def total(self) -> int:
        """Unused credit after the last month stays out, like energy left in the battery."""
        return self.bill.total + self.wear_paise + self.missed_car_paise


def wear_cost(discharged_wh: int, rate: int) -> int:
    """Wear in paise, at a rate for each kWh that the battery gave, in cuts as well."""
    return rounded(discharged_wh * rate, 100_000)


def missed_car_cost(missed_wh: int) -> int:
    """In paise."""
    return rounded(missed_wh * MISSED_CAR_RATE, 100_000)


def score(
    run: Run, home: Home, tariff: Tariff, wear_rate: int, choices: Choices | None = None
) -> Score:
    """The year's bills, plus wear for each kWh the battery gives, plus what the car missed."""
    bills = year(run.months(tariff), home, tariff, choices)
    return Score(bills, wear_cost(run.discharged_wh, wear_rate), missed_car_cost(run.missed_car_wh))
