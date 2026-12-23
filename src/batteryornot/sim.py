"""Run a home through a year, one step at a time.

A controller sees only a View: the present step, the past, and what is known in advance. What it
asks for is applied within what the battery, the car and the grid can do. Any request that had to be
changed is counted.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from itertools import groupby
from typing import Protocol

from batteryornot.bill import Choices, Home, YearBill, ceil, rounded, year
from batteryornot.home import Battery, HomeYear, Session
from batteryornot.meter import Readings, Step, read_meter
from batteryornot.tariff import Tariff

CAR_W = 3300
"""A common home charger: 15 A at 220 V."""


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
    """Read-only. The simulator adds a step only once it is over."""

    def __init__(self, steps: list[Past]) -> None:
        self._steps = steps

    def __len__(self) -> int:
        return len(self._steps)

    def __getitem__(self, index):  # type: ignore[no-untyped-def]
        return self._steps[index]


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
    car: CarView | None
    past: Sequence[Past]


@dataclass(frozen=True)
class Action:
    battery_wh: int = 0
    """Above zero charges the battery and below zero discharges it, as seen by the house."""
    car_wh: int = 0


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
    missed_car_wh: int

    @property
    def discharged_wh(self) -> int:
        return sum(-min(step.battery_wh, 0) for step in self.steps)

    def months(self, tariff: Tariff) -> list[Readings]:
        """Readings by month. Each step is netted as a whole, so long steps hide some traffic."""
        minutes = self.home.minutes
        meter = [
            Step(s.start, minutes, s.imported_wh, s.exported_wh, s.solar_wh - lost)
            for s, lost in zip(self.steps, self.wasted, strict=True)
        ]
        by_month = groupby(meter, key=lambda s: (s.start.year, s.start.month))
        return [read_meter(group, tariff) for _, group in by_month]


def charge_most(battery: Battery, stored: int, minutes: int) -> int:
    room = (battery.capacity_wh - stored) * 1000 // battery.into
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


def simulate(home: HomeYear, battery: Battery, solar_w: int, controller: Controller) -> Run:
    """The battery starts empty, and energy left in it at the end earns nothing."""
    minutes = home.minutes
    car_most = CAR_W * minutes // 60
    past: list[Past] = []
    history = History(past)
    stored = [0]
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
        solar = sun * solar_w // 1000
        have = stored[-1]
        car = None
        if session:
            left = session.leave - index
            most = min(need, car_most)
            must = clamp(need - car_most * (left - 1), 0, most)
            leaves = now + timedelta(minutes=minutes * left)
            car = CarView(need, leaves, most, must)
        fill = charge_most(battery, have, minutes)
        give = discharge_most(battery, have, minutes)
        view = View(now, minutes, load, solar, grid, have, fill, give, car, history)
        asked = controller.decide(view)

        if grid:
            charged = clamp(asked.car_wh, car.must_wh, car.most_wh) if car else 0
            moved = clamp(asked.battery_wh, -give, fill)
            corrections += Action(moved, charged) != asked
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
        need -= charged
        stored.append(after(battery, have, moved))
        past.append(Past(now, load, solar, charged, moved, imported, exported, grid))
    if session:
        missed += need
    return Run(
        home, tuple(past), tuple(stored), tuple(unserved), tuple(wasted), corrections, missed
    )


@dataclass(frozen=True)
class Score:
    bill: YearBill
    wear_paise: int

    @property
    def total(self) -> int:
        """Unused credit after the last month stays out, like energy left in the battery."""
        return self.bill.total + self.wear_paise


def score(
    run: Run, home: Home, tariff: Tariff, wear_rate: int, choices: Choices | None = None
) -> Score:
    """The year's bills, plus wear at a rate for each kWh the battery gives."""
    bills = year(run.months(tariff), home, tariff, choices)
    return Score(bills, rounded(run.discharged_wh * wear_rate, 100_000))
