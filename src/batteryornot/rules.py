"""Simple rules, the kind that a home battery can follow without a planner.

Their hours are chosen on training homes only, so that a planner has a fair opponent.
"""

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace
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
    give: Window = ALL_DAY
    """When the battery may serve the home."""
    export: bool = False
    """In that window, discharge at full power and export what the home doesn't use."""
    fill: Window | None = None
    """When to fill the battery from the grid."""

    def decide(self, view: View) -> Action:
        minute = view.now.hour * 60 + view.now.minute
        car = 0
        if view.car:
            waits = self.car_from is not None and inside(minute, (EVENING, self.car_from))
            car = view.car.must_wh if waits else view.car.most_wh
        if not self.battery:
            return Action(0, car)
        net = view.load_wh + car - view.solar_wh
        if self.export and inside(minute, self.give):
            return Action(-view.discharge_most_wh, car)
        if self.fill and inside(minute, self.fill):
            return Action(view.charge_most_wh, car)
        if net < 0:
            return Action(min(-net, view.charge_most_wh), car)
        if inside(minute, self.give):
            return Action(-min(net, view.discharge_most_wh), car)
        return Action(0, car)


DO_NOTHING = Rule("do nothing")
CAR_LATER = Rule("charge the car later")
STORE_SUN = Rule("store spare sun", battery=True)
SAVE_FOR_PEAK = Rule("save the battery for the evening", battery=True)
EXPORT_AT_PEAK = Rule("export in the evening", battery=True, export=True)
FILL_WHEN_CHEAP = Rule("fill from the grid when cheap", battery=True)
RULES = (DO_NOTHING, CAR_LATER, STORE_SUN, SAVE_FOR_PEAK, EXPORT_AT_PEAK, FILL_WHEN_CHEAP)

CAR_TIMES = (None, 22 * 60, 23 * 60, 0, 2 * 60)
EVENINGS: tuple[Window, ...] = tuple(
    (start * 60, end * 60) for start, end in product((17, 18), (22, 23, 24, 6))
)
FILLS: tuple[Window, ...] = ((9 * 60, 17 * 60), (6 * 60, 18 * 60), (0, 6 * 60))


def choices(rule: Rule) -> list[Rule]:
    """Every setting that may be tried for a rule, except the car's."""
    if rule in (DO_NOTHING, CAR_LATER, STORE_SUN):
        return [rule]
    fills = FILLS if rule is FILL_WHEN_CHEAP else (None,)
    return [replace(rule, give=give, fill=fill) for give, fill in product(EVENINGS, fills)]


Cost = Callable[[Rule, HomeYear], int]
"""A home's yearly cost under a rule, in paise."""


def tune(
    training: Sequence[HomeYear], cost: Cost, rules: Iterable[Rule] = RULES
) -> dict[str, Rule]:
    """The cheapest setting of each rule over the training homes. It is given no other home."""
    if not training:
        raise ValueError("no training homes")

    def total(rule: Rule) -> int:
        return sum(cost(rule, home) for home in training)

    car_from = min(CAR_TIMES, key=lambda at: total(replace(CAR_LATER, car_from=at)))
    best = {}
    for rule in rules:
        timed = rule if rule is DO_NOTHING else replace(rule, car_from=car_from)
        options = [replace(o, car_from=timed.car_from) for o in choices(rule)]
        best[rule.name] = options[0] if len(options) == 1 else min(options, key=total)
    return best
