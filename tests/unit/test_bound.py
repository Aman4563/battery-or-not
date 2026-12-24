"""The lower bound: nothing that runs in the simulator may ever score below it."""

import random
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any

import pytest

from batteryornot.bill import Home, ways
from batteryornot.bound import LOWER_BOUND, lower_bound
from batteryornot.home import Battery, HomeYear, Session
from batteryornot.outlook import Follow, Setting
from batteryornot.planner import Known, Planner
from batteryornot.rules import DO_NOTHING, RULES, hours
from batteryornot.sim import Action, Controller, View, score, simulate
from batteryornot.tariff import SCALE, load

BATTERY = Battery(4000, 2000)


def month(seed: int, *, cuts: float = 0.0, months: int = 1, scale: float = 1.0) -> HomeYear:
    """From 1 February, so that two months cross the end of March."""
    rng = random.Random(seed)
    steps = (28 if months == 1 else 59) * 24
    cars = tuple(
        Session(day * 24 + 19, day * 24 + rng.randrange(22, 31), rng.randrange(3000, 14_000))
        for day in range(steps // 24 - 1)
        if rng.random() < 0.4
    )
    most = [1500 if 17 <= i % 24 < 23 else 500 for i in range(steps)]
    return HomeYear(
        "made up",
        datetime(2027, 2, 1),
        60,
        tuple(int(scale * rng.randrange(100, high)) for high in most),
        tuple(rng.randrange(200, 800) if 8 <= i % 24 < 16 else 0 for i in range(steps)),
        cars,
        tuple(rng.random() >= cuts for _ in range(steps)),
        ("everything",),
    )


class Wild:
    """Asks at random, but never for an export from the battery if the home may not export."""

    def __init__(self, seed: int, *, may_sell: bool) -> None:
        self.rng = random.Random(seed)
        self.may_sell = may_sell

    def decide(self, view: View) -> Action:
        car = self.rng.choice((0, view.car.most_wh)) if view.car else 0
        least = -5000 if self.may_sell else -max(view.load_wh + car - view.solar_wh, 0)
        return Action(max(self.rng.choice((-5000, -300, 0, 0, 400, 5000)), least), car)


class Forgets:
    """Leaves the car to the last moment, and so to the cuts."""

    def decide(self, view: View) -> Action:
        return Action()


def scores(home: HomeYear, setting: Setting, controllers: list[Controller]) -> list[float]:
    rate = round(setting.wear * SCALE)
    found = []
    for controller in controllers:
        run = simulate(home, setting.battery, setting.home.solar_w, controller)
        found.append(score(run, setting.home, setting.tariff, rate, setting.choices).total / 100)
    return found


def settings() -> list[Setting]:
    """Every reading of every tariff, net billing, a home without solar, and two that pay a grid
    support charge or have units kept back.
    """
    found = []
    homes = [
        ("kerala-lt1", "kerala-2025-net-metering", 5000),
        ("kerala-lt1", "kerala-2025-net-billing", 5000),
        ("kerala-lt1", None, 5000),
        ("bihar-ds2", "bihar-2018-same-zone", 5000),
        ("bihar-ds2", None, 5000),
        ("maharashtra-lt1b", "maharashtra-2019-net-metering", 5000),
        ("maharashtra-lt1b", "maharashtra-2019-net-metering", 12_000),
    ]
    for tariff_id, scheme, load_w in homes:
        tariff = load(tariff_id)
        home = Home("three_phase", load_w, 3000 if scheme else 0, scheme, on_time_of_day=True)
        for way, choices in ways(home, tariff, datetime(2027, 2, 1).date()):
            found.append(Setting(way, tariff, BATTERY, 1.0, choices))
    return found


SETTINGS = settings()


def label(setting: Setting) -> str:
    return f"{setting.tariff.id} {setting.home.scheme} {SETTINGS.index(setting)}"


@pytest.mark.parametrize("cuts", [0.0, 0.1])
@pytest.mark.parametrize("setting", SETTINGS, ids=label)
def test_nothing_scores_below_the_bound(setting: Setting, cuts: float) -> None:
    index = SETTINGS.index(setting)
    # Every third home crosses the end of March, when units and credit are settled.
    months, scale = ((2, 0.5), (1, 1.0), (1, 1.6))[index % 3]
    home = month(index, cuts=cuts, months=months, scale=scale)
    bound = lower_bound(home, setting)
    assert bound.complete
    assert bound.claim is LOWER_BOUND
    may_sell = setting.home.scheme is not None
    rules = [r for rule in RULES for r in hours(rule)[::17] if may_sell or not r.export]
    wild: list[Controller] = [Wild(n, may_sell=may_sell) for n in range(20)]
    best = min(scores(home, setting, [*rules, *wild, Forgets()]))
    assert bound.rupees <= best
    assert bound.rupees <= bound.found


def find(scheme: str) -> Setting:
    return next(setting for setting in SETTINGS if setting.home.scheme == scheme)


GAP = 2.0
"""Rupees by which the planner may miss the bound with a perfect forecast. Where they come from:
0.25 is the bound's own allowance for rounding. Then the planner stays up to 0.05 units from limits,
which costs a few units at most a slab's difference in price, and stored energy is rounded down to a
whole watt-hour at every step. A limit that is lost costs far more: Rs 76 or more in the trials.
"""


def tight(home: HomeYear) -> HomeYear:
    """Nobody is home for 14 days. Then come car stays so short that nearly every hour has to
    charge.
    """
    empty = 14 * 24
    rng = random.Random(1)
    cars = tuple(
        Session(day * 24 + 19, day * 24 + 23, rng.randrange(11_800, 12_600))
        for day in (16, 19, 23, 26)
    )
    return replace(
        home,
        load=(*[0] * empty, *home.load[empty:]),
        sun=(*[0] * empty, *home.sun[empty:]),
        cars=cars,
    )


def each_scheme_first(settings: list[Setting]) -> list[Any]:
    """Every setting. All but one for each tariff and scheme are left to the long run on main."""
    seen, cases = set[tuple[str, str | None]](), []
    for setting in settings:
        scheme = (setting.tariff.id, setting.home.scheme)
        slow = [pytest.mark.slow] if scheme in seen else []
        cases.append(pytest.param(setting, marks=slow, id=label(setting)))
        seen.add(scheme)
    return cases


@pytest.mark.parametrize("setting", each_scheme_first(SETTINGS))
def test_with_a_perfect_forecast_the_planner_comes_close_to_the_bound(setting: Setting) -> None:
    """Whatever the tariff and the reading. It also shows that the bound isn't far too low."""
    home = tight(month(5))
    bound = lower_bound(home, setting)
    planner = Planner(setting, Known(home, setting.home.solar_w))
    [planned] = scores(home, setting, [planner])
    assert bound.complete
    assert planner.failures == planner.unfinished == 0
    assert bound.rupees <= planned <= bound.rupees + GAP


@dataclass
class Between:
    """The planner decides from one step up to another. Before that nothing is stored, and after it
    the last plan goes on.
    """

    planner: Planner
    first: int
    last: int

    def decide(self, view: View) -> Action:
        if len(view.past) < self.first:
            return DO_NOTHING.decide(view)
        if len(view.past) < self.last:
            return self.planner.decide(view)
        may_sell = self.planner.setting.home.scheme is not None
        return Follow(self.planner._schedule, may_sell).decide(view)


def gap(home: HomeYear, setting: Setting, days: tuple[int, int]) -> float:
    """Rupees by which the planner misses the bound. Outside these days the home has no use for a
    battery, so doing nothing is as good as anything.
    """
    planner = Planner(setting, Known(home, setting.home.solar_w))
    bound = lower_bound(home, setting)
    assert bound.complete
    [planned] = scores(home, setting, [Between(planner, days[0] * 24, days[1] * 24)])
    assert planner.failures == 0
    return planned - bound.rupees


def only(home: HomeYear, days: tuple[int, int]) -> HomeYear:
    """The same home, away on all other days."""
    inside = [days[0] <= i // 24 < days[1] for i in range(len(home.load))]
    return replace(
        home,
        load=tuple(wh if use else 0 for wh, use in zip(home.load, inside, strict=True)),
        sun=tuple(wh if use else 0 for wh, use in zip(home.sun, inside, strict=True)),
        cars=(),
    )


LIMITS = {"kerala-lt1": (250, 300, 400), "bihar-ds2": (125,), "maharashtra-lt1b": (100, 300)}
UNDER_A_LIMIT = 1.0
"""Rupees. The month is almost over a limit already, so nearly all of its cost is fixed."""


@pytest.mark.parametrize("setting", each_scheme_first(SETTINGS))
def test_a_home_just_under_a_limit_stays_close_to_the_bound(setting: Setting) -> None:
    """Wear is so dear here that the battery is only worth using for a limit."""
    steps = 28 * 24
    for limit in LIMITS[setting.tariff.id]:
        end = limit * 1000 - 45
        load = tuple(end * (i + 1) // steps - end * i // steps for i in range(steps))
        home = replace(month(0), load=load, sun=(0,) * steps, cars=())
        assert 0 <= gap(home, replace(setting, wear=20.0), (26, 28)) <= UNDER_A_LIMIT


CAR_ACROSS_MONTHS = 2.0
"""Rupees for two months. The bound's own allowance for rounding is 0.5 of it."""
CAR_ACROSS_BY_SCHEME = {"bihar-2018-same-zone": 95.0}
"""Readings that miss by more. Under same-zone netting an exported unit only cancels an import in
the same time-of-day zone. The bound sees both months and both car stays at once; the planner plans
a day and 36 hours at a time, and near a month boundary it can't match that netting.
"""


@pytest.mark.parametrize("setting", each_scheme_first(SETTINGS))
def test_a_car_that_stays_across_a_month_end_stays_close_to_the_bound(setting: Setting) -> None:
    home = only(month(3, months=2), (25, 31))
    night = 27 * 24 + 19
    home = replace(
        home, cars=(Session(night - 48, night - 36, 8000), Session(night, night + 12, 9000))
    )
    most = CAR_ACROSS_BY_SCHEME.get(setting.home.scheme or "", CAR_ACROSS_MONTHS)
    assert 0 <= gap(home, setting, (25, 31)) <= most


CARRIED = 2.0
"""Rupees for two months, for most tariffs. The two below miss by more. The bound knows from the
start what July needs. The planner looks into July only in the last two and a half days of June,
and before that a unit that is left over has a guessed worth.
"""
CARRIED_AND_USED = {"kerala-2025-net-metering": 20.0, "bihar-2018-same-zone": 6.0}
CARRIED_AND_LEFT = {"bihar-2018-same-zone": 55.0}


def carried(july_load: int) -> HomeYear:
    """Much sun in the last days of June, and none in July."""
    both = month(4, months=2)
    steps, june = 61 * 24, 30 * 24
    load, sun = (both.load * 2)[:steps], (both.sun * 2)[:steps]
    home = replace(both, start=datetime(2026, 6, 1), load=load, sun=sun, grid=(True,) * steps)
    home = only(home, (24, 36))
    return replace(
        home,
        load=tuple(wh if i < june else july_load * wh for i, wh in enumerate(home.load)),
        sun=tuple(2 * wh if i < june else 0 for i, wh in enumerate(home.sun)),
    )


BANKING = [setting for setting in SETTINGS if setting.home.scheme]


@pytest.mark.parametrize("setting", each_scheme_first(BANKING))
def test_units_carried_and_used_next_month_stay_near_the_bound(setting: Setting) -> None:
    most = CARRIED_AND_USED.get(setting.home.scheme or "", CARRIED)
    assert 0 <= gap(carried(4), setting, (24, 36)) <= most


@pytest.mark.parametrize("setting", each_scheme_first(BANKING))
def test_units_carried_and_never_used_stay_near_the_bound(setting: Setting) -> None:
    """The bound knows that they are worth nothing in the end."""
    most = CARRIED_AND_LEFT.get(setting.home.scheme or "", CARRIED)
    assert 0 <= gap(carried(1), setting, (24, 36)) <= most


def test_a_solve_that_stops_early_reports_what_it_had_proven() -> None:
    setting, home = find("kerala-2025-net-metering"), month(0, scale=0.5)
    done, stopped = lower_bound(home, setting), lower_bound(home, setting, nodes=1)
    assert done.complete
    assert not stopped.complete
    # Not its best plan, which is above the true least.
    assert stopped.rupees < done.rupees <= done.found <= stopped.found + 0.01


def test_the_car_may_miss_energy_only_at_its_price() -> None:
    """With two hours of cut at its end, this stay leaves the car short if it waits. The bound would
    be Rs 49 lower if that cost nothing.
    """
    home = month(5)
    grid = [True] * len(home.load)
    grid[29:31] = [False, False]
    home = replace(home, cars=(Session(19, 31, 9000),), grid=tuple(grid))
    setting = find("bihar-2018-same-zone")
    bound = lower_bound(home, setting)
    planner = Planner(setting, Known(home, setting.home.solar_w))
    waits, planned = scores(home, setting, [Forgets(), planner])
    assert bound.rupees <= planned <= bound.rupees + GAP
    assert waits > planned
