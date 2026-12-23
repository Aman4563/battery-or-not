"""Simple rules, the kind that a home battery can follow without a planner.

Their settings are chosen on training homes only, so that a planner has a fair opponent.
"""

from calendar import monthrange
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, replace
from functools import cache
from itertools import product

from batteryornot.home import HomeYear
from batteryornot.sim import Action, View
from batteryornot.tariff import DAY

Window = tuple[int, int]
"""From one minute of the day to another. It may run past midnight."""

ALL_DAY: Window = (0, DAY)
EVENING = 17 * 60


def inside(minute: int, window: Window) -> bool:
    start, end = window
    return start <= minute < end if start <= end else minute >= start or minute < end


@dataclass(frozen=True)
class Rule:
    name: str
    battery: bool = False
    """Spare sun goes into the battery. What the home can't store is exported."""
    car_from: int | None = None
    """Between 17:00 and this time the car waits. None charges it at once."""
    spread_car: bool = False
    """Charge the car evenly until it leaves, and not as fast as it can."""
    draw_most_w: int | None = None
    """Hold the draw from the grid under this. The car slows down, and the battery helps."""
    give: Window = ALL_DAY
    """When the battery may serve the home."""
    feeds_car: bool = True
    """Whether the battery may charge the car."""
    export: bool = False
    """In that window, discharge at full power and export what the home doesn't use."""
    fill: Window | None = None
    """When to fill the battery from the grid."""
    fill_to_percent: int = 100
    """How full to make it from the grid."""
    units: int | None = None
    """Watch the month. Fill from the grid only while the home is on course to use more units than
    this, and export stored energy only while it is not.
    """
    net_units: bool = False
    """Count units taken less units sent."""

    def decide(self, view: View) -> Action:
        if not view.grid:
            return Action()
        minute = view.now.hour * 60 + view.now.minute
        most = None if self.draw_most_w is None else self.draw_most_w * view.minutes // 60
        own = view.load_wh - view.solar_wh
        car = self._car(view, minute, None if most is None else max(most - own, 0))
        if not self.battery:
            return Action(0, car)
        net = own + car
        serving = inside(minute, self.give)
        over = self.units is None or self._units(view) > self.units
        if self.export and serving and (self.units is None or not over):
            return Action(-view.discharge_most_wh, car)
        fill = max(-net, 0)
        if self.fill and over and inside(minute, self.fill):
            wanted = view.capacity_wh * self.fill_to_percent // 100 - view.stored_wh
            if most is not None:
                wanted = min(wanted, most - net)
            fill = max(fill, wanted)
        if fill > 0:
            return Action(min(fill, view.charge_most_wh), car)
        need = net if serving else 0
        if most is not None:
            need = max(need, net - most)
        if not self.feeds_car:
            need = min(need, own)
        return Action(-min(max(need, 0), view.discharge_most_wh), car)

    def _car(self, view: View, minute: int, room: int | None) -> int:
        if not view.car:
            return 0
        car = view.car.most_wh
        if self.car_from is not None and inside(minute, (EVENING, self.car_from)):
            car = 0
        elif self.spread_car:
            left = (view.car.leaves - view.now).total_seconds() / 60 / view.minutes
            car = min(car, -int(-view.car.need_wh // left))
        if room is not None:
            car = min(car, room)
        return max(car, view.car.must_wh)

    def _units(self, view: View) -> float:
        """The units that this month will end with, at its pace so far."""
        minutes = ((view.now.day - 1) * 24 + view.now.hour) * 60 + view.now.minute
        if not minutes:
            return 0
        used = view.month_taken_wh - (view.month_sent_wh if self.net_units else 0)
        whole = monthrange(view.now.year, view.now.month)[1] * DAY
        return used * whole / minutes / 1000

    @property
    def settings(self) -> str:
        """The settings in words."""

        def clock(at: int) -> str:
            return f"{at // 60 % 24:02}:{at % 60:02}"

        said = []
        if self.car_from is not None:
            said.append(f"car waits from 17:00 to {clock(self.car_from)}")
        if self.spread_car:
            said.append("car charged evenly")
        if self.draw_most_w is not None:
            said.append(f"grid draw held under {self.draw_most_w / 1000:g} kW")
        if self.battery and self.give != ALL_DAY:
            said.append(f"battery serves {clock(self.give[0])} to {clock(self.give[1])}")
        if self.battery and not self.feeds_car:
            said.append("battery never feeds the car")
        if self.fill:
            said.append(
                f"fills to {self.fill_to_percent}% from {clock(self.fill[0])} to "
                f"{clock(self.fill[1])}"
            )
        if self.units is not None:
            kind = "net units" if self.net_units else "units"
            said.append(f"watches for {self.units} {kind} a month")
        return ", ".join(said) or "no settings"


CAR_TIMES = (None, 22 * 60, 23 * 60, 0, 2 * 60)
EVENINGS: tuple[Window, ...] = tuple(
    (start * 60, end * 60) for start, end in product((17, 18), (22, 23, 24, 6))
)
FILLS: tuple[Window, ...] = ((9 * 60, 17 * 60), (6 * 60, 18 * 60), (0, 6 * 60))
DRAWS = (None, 2000, 3000, 4000)
FILL_LEVELS = (100, 75, 50, 25)
UNITS = (250, 100, 300, 400, 500)

DO_NOTHING = Rule("do nothing")
CAR_LATER = Rule("charge the car later", car_from=22 * 60)
STORE_SUN = Rule("store spare sun", battery=True)
SAVE_FOR_PEAK = Rule("save the battery for the evening", battery=True, give=EVENINGS[0])
EXPORT_AT_PEAK = replace(SAVE_FOR_PEAK, name="export in the evening", export=True)
FILL_WHEN_CHEAP = replace(SAVE_FOR_PEAK, name="fill from the grid when cheap", fill=FILLS[0])
FILL_AND_EXPORT = replace(FILL_WHEN_CHEAP, name="fill when cheap, export at peak", export=True)
WATCH_UNITS = replace(FILL_AND_EXPORT, name="watch the month's units", units=UNITS[0])
RULES = (
    DO_NOTHING,
    CAR_LATER,
    STORE_SUN,
    SAVE_FOR_PEAK,
    EXPORT_AT_PEAK,
    FILL_WHEN_CHEAP,
    FILL_AND_EXPORT,
    WATCH_UNITS,
)


def hours(rule: Rule) -> list[Rule]:
    """The rule with every mix of car time and battery hours that it can have."""
    if rule.name == DO_NOTHING.name:
        return [rule]
    gives = (rule.give,) if rule.give == ALL_DAY else EVENINGS
    fills = FILLS if rule.fill else (None,)
    return [
        replace(rule, car_from=car, give=give, fill=fill)
        for car, give, fill in product(CAR_TIMES, gives, fills)
    ]


def others(rule: Rule) -> Iterator[Callable[[Rule], list[Rule]]]:
    """For each other setting that the rule can have, a way to list its values."""
    if rule.name == DO_NOTHING.name:
        return
    yield lambda r: [replace(r, spread_car=value) for value in (False, True)]
    yield lambda r: [replace(r, draw_most_w=value) for value in DRAWS]
    if rule.battery:
        yield lambda r: [replace(r, feeds_car=value) for value in (True, False)]
    if rule.fill:
        yield lambda r: [replace(r, fill_to_percent=value) for value in FILL_LEVELS]
    if rule.units is not None:
        yield lambda r: [
            replace(r, units=units, net_units=net) for units, net in product(UNITS, (False, True))
        ]


Cost = Callable[[Rule, HomeYear], int | None]
"""A home's yearly cost under a rule, in paise. None refuses the rule for that home."""


def total_cost(rule: Rule, homes: Sequence[HomeYear], cost: Cost) -> float:
    """Over all the homes. A rule that is refused for one of them costs more than any other."""
    costs = [cost(rule, home) for home in homes]
    return sum(c if c is not None else float("inf") for c in costs)


def tune(
    training: Sequence[HomeYear], cost: Cost, rules: Iterable[Rule] = RULES
) -> dict[str, Rule]:
    """The cheapest settings of each rule over the training homes. It is given no other home.

    The car's time and the battery's hours are tried in every mix. The other settings then change
    one at a time, and all of it repeats until nothing gets cheaper.
    """
    if not training:
        raise ValueError("no training homes")

    @cache
    def total(rule: Rule) -> float:
        return total_cost(rule, training, cost)

    best = {}
    for rule in rules:
        now = rule
        while True:
            before = now
            now = min([now, *hours(now)], key=total)
            for values in others(rule):
                now = min([now, *values(now)], key=total)
            if total(now) >= total(before):
                break
        best[rule.name] = now
    return best
