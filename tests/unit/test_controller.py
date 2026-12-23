"""The planner as a controller, inside the simulator."""

import contextlib
import random
from collections.abc import Callable
from dataclasses import astuple, replace
from datetime import datetime, timedelta
from typing import Any

import pytest

from batteryornot.bill import Bank, Home, bill
from batteryornot.home import Battery, HomeYear, Session
from batteryornot.meter import Step, read_meter
from batteryornot.planner import (
    MONTH_PLAN,
    NEXT_36_HOURS,
    Known,
    PeriodPlan,
    Planner,
    Proof,
    SameAsYesterday,
    Setting,
)
from batteryornot.rules import DO_NOTHING, RULES, Rule, tune
from batteryornot.sim import Action, Controller, View, score, simulate
from batteryornot.tariff import load

BATTERY = Battery(5000, 2500)
WEAR = 10_000


def days_of(seed: int, *, cuts: float = 0.0, days: int = 30) -> HomeYear:
    rng = random.Random(seed)
    steps = days * 24
    cars = tuple(
        Session(day * 24 + 19, day * 24 + 31, rng.randrange(3000, 9000))
        for day in range(days - 1)
        if rng.random() < 0.6
    )
    return HomeYear(
        "made up",
        datetime(2026, 6, 1),
        60,
        tuple(rng.randrange(200, 2500 if 17 <= i % 24 < 23 else 900) for i in range(steps)),
        tuple(rng.randrange(300, 800) if 8 <= i % 24 < 16 else 0 for i in range(steps)),
        cars,
        tuple(rng.random() >= cuts for _ in range(steps)),
        ("everything",),
    )


def setting(tariff_id: str, scheme: str | None) -> Setting:
    home = Home("three_phase", 5000, 3000 if scheme else 0, scheme, on_time_of_day=True)
    return Setting(home, load(tariff_id), BATTERY, WEAR / 10_000)


class From:
    """Nothing is stored before a day. From then on another controller decides."""

    def __init__(self, day: int, controller: Controller) -> None:
        self.first = day * 24
        self.controller = controller

    def decide(self, view: View) -> Action:
        if len(view.past) < self.first:
            return DO_NOTHING.decide(view)
        return self.controller.decide(view)


CASES = [
    ("kerala-lt1", "kerala-2025-net-billing"),
    ("kerala-lt1", "kerala-2025-net-metering"),
    ("kerala-lt1", "kerala-2020-net-metering"),
    ("bihar-ds2", "bihar-2018-same-zone"),
    ("bihar-ds2", "bihar-2018-any-hour"),
    ("maharashtra-lt1b", "maharashtra-2019-net-metering"),
    ("kerala-lt1", None),
]


class Watched:
    """Checks each request and claim as the planner makes them."""

    def __init__(self, planner: Planner) -> None:
        self.planner = planner

    def decide(self, view: View) -> Action:
        action = self.planner.decide(view)
        assert -view.discharge_most_wh <= action.battery_wh <= view.charge_most_wh
        if view.grid:
            plan = self.planner.next
            assert plan
            assert plan.proof.gap < 0.01
            assert plan.claim is (NEXT_36_HOURS if plan.inside else None)
        return action


@pytest.mark.parametrize(("tariff_id", "scheme"), CASES)
def test_the_planner_runs_across_a_month_end(tariff_id: str, scheme: str | None) -> None:
    here = setting(tariff_id, scheme)
    home = days_of(1, cuts=0.05, days=32)
    planner = Planner(here, SameAsYesterday())
    run = simulate(home, BATTERY, here.home.solar_w, From(28, Watched(planner)))
    assert planner.failures == 0
    assert run.corrections == 0
    assert run.missed_car_wh == 0 or not all(home.grid)
    assert planner.period
    assert planner.period.claim is MONTH_PLAN


@pytest.mark.parametrize(("tariff_id", "scheme"), CASES)
def test_the_planner_with_a_perfect_forecast_beats_every_rule(
    tariff_id: str, scheme: str | None
) -> None:
    """Every rule, tuned on this very home. They run on a month's last days."""
    here = setting(tariff_id, scheme)
    home = days_of(2)

    def cost(controller: Planner | Rule) -> int:
        run = simulate(home, BATTERY, here.home.solar_w, From(24, controller))
        return score(run, here.home, here.tariff, WEAR).total

    # A home without a scheme can't export.
    rules = [rule for rule in RULES if scheme or not rule.export]
    tuned = tune([home], lambda rule, _: cost(rule), rules)
    best = min(cost(rule) for rule in tuned.values())
    planner = Planner(here, Known(home, here.home.solar_w))
    planned = cost(planner)
    assert planner.released == planner.failures == 0
    assert planned <= best + 100


def another_future(home: HomeYear, cut: int, seed: int, load_most: int) -> HomeYear:
    """The same home up to and including a step. After it come other days, under another id."""
    rng = random.Random(seed)
    after = range(cut + 1, len(home.load))
    keep = [car for car in home.cars if car.arrive <= cut]
    end = max(cut + 1, keep[-1].leave if keep else 0)
    arrive = max(end, cut + rng.randrange(1, 9))
    later = [Session(arrive, arrive + 6, 5000)] if arrive + 6 <= len(home.load) else []
    return replace(
        home,
        id=f"until {cut}, then {seed}",
        load=(*home.load[: cut + 1], *(rng.randrange(load_most) for _ in after)),
        sun=(
            *home.sun[: cut + 1],
            *(rng.randrange(1000) if 6 <= i % 24 < 18 else 0 for i in after),
        ),
        grid=(*home.grid[: cut + 1], *(rng.random() > 0.2 for _ in after)),
        cars=(*keep, *later),
    )


def check_no_look_ahead(make: Callable[[HomeYear], Controller], home: HomeYear) -> None:
    """Nothing after a step may change what is asked in it, at any hour of the day."""

    def asked(one: HomeYear, last: int) -> list[Action]:
        seen: list[Action] = []
        inner = make(one)

        class Stop(Exception):
            pass

        class Watch:
            def decide(self, view: View) -> Action:
                seen.append(inner.decide(view))
                if len(seen) > last:
                    raise Stop
                return seen[-1]

        with contextlib.suppress(Stop):
            simulate(one, BATTERY, 3000, Watch())
        return seen

    whole = asked(home, len(home.load))
    cuts = range(0, 24 * 5, 5)
    assert {cut % 24 for cut in cuts} == set(range(24))
    for n, cut in enumerate(cuts):
        # A future with almost no use, then one with far more than this home ever had.
        changed = another_future(home, cut, n, 100 if n % 2 else 12_000)
        assert asked(changed, cut) == whole[: cut + 1]


def test_the_future_never_changes_what_the_planner_asks_for() -> None:
    here = setting("kerala-lt1", "kerala-2025-net-billing")
    check_no_look_ahead(lambda _: Planner(here, SameAsYesterday()), days_of(3, days=6))


def test_a_planner_that_knows_the_future_is_caught() -> None:
    here = setting("kerala-lt1", "kerala-2025-net-billing")
    with pytest.raises(AssertionError):
        check_no_look_ahead(lambda home: Planner(here, Known(home, 3000)), days_of(3, days=6))


def test_yesterday_is_repeated_and_nothing_else() -> None:
    home = days_of(5, days=6)
    forecast = SameAsYesterday()
    asked: list[tuple[int, list[float], list[tuple[Any, ...]]]] = []

    class Asks:
        def decide(self, view: View) -> Action:
            forecast.see(view)
            steps, stays = forecast.ahead(view, view.now + timedelta(hours=36))
            if len(view.past) == 60:
                asked.append(
                    (
                        len(steps),
                        [s.load for s in steps],
                        [astuple(s) for s in stays],
                    )
                )
            return Action()

    simulate(home, BATTERY, 3000, Asks())
    [(count, loads, stays)] = asked
    assert count == 35
    assert loads[:23] == [wh / 1000 for wh in home.load[37:60]]
    assert loads[23] == home.load[60] / 1000
    seen = [car for car in home.cars if car.arrive <= 60]
    for arrive, leave, need in stays:
        assert (61 + arrive) % 24 == seen[-1].arrive % 24
        assert leave - arrive == 12
        assert need == seen[-1].need_wh / 1000


def test_no_claim_without_a_finished_solve_to_the_end_of_the_month() -> None:
    done, stopped = Proof(100.0, 100.0, complete=True), Proof(100.0, 90.0, complete=False)
    assert PeriodPlan(done, reaches_end=True, picked={}).claim is MONTH_PLAN
    assert PeriodPlan(done, reaches_end=False, picked={}).claim is None
    assert PeriodPlan(stopped, reaches_end=True, picked={}).claim is None
    assert stopped.gap == 10


@pytest.mark.parametrize(
    ("scheme", "tariff_id"),
    [
        ("maharashtra-2019-net-metering", "maharashtra-lt1b"),
        ("kerala-2025-net-billing", "kerala-lt1"),
    ],
)
@pytest.mark.parametrize("month", [6, 3])
def test_the_planner_keeps_its_own_bank_like_the_bill(
    tariff_id: str, scheme: str, month: int
) -> None:
    here = setting(tariff_id, scheme)
    home = replace(days_of(6, days=32), cars=(), start=datetime(2026 + (month == 3), month, 1))
    home = replace(
        home, load=tuple(wh // 4 for wh in home.load), sun=tuple(2 * s for s in home.sun)
    )
    planner = Planner(here, SameAsYesterday())
    last = (30 if month == 6 else 31) * 24

    run = simulate(home, BATTERY, 3000, From(last // 24, planner))
    steps = [Step(s.start, 60, s.imported_wh, s.exported_wh, s.solar_wh) for s in run.steps[:last]]
    closed = bill(read_meter(steps, here.tariff), here.home, here.tariff).bank
    assert closed != Bank()
    assert planner.bank == (closed if month == 6 else Bank())


def test_a_solve_that_stops_early_makes_no_claim_and_its_bound_still_holds() -> None:
    """This month takes a search. The first branch alone doesn't settle it."""
    here = setting("kerala-lt1", "kerala-2025-net-metering")
    home = days_of(2)

    class First(Exception):
        pass

    def month(nodes: int) -> Planner:
        planner = Planner(here, Known(home, 3000), nodes=nodes)

        class Once:
            def decide(self, view: View) -> Action:
                planner.decide(view)
                raise First

        with contextlib.suppress(First):
            simulate(home, BATTERY, 3000, Once())
        return planner

    done, stopped, again = month(2000).period, month(1), month(1)
    assert done and stopped.period and again.period
    assert done.claim is MONTH_PLAN
    assert stopped.period.claim is None
    assert stopped.unfinished
    # The same limit gives the same plan, however busy the computer is.
    assert stopped.period == again.period
    best = done.proof.cost
    assert stopped.period.proof.bound <= best + 1e-6 <= stopped.period.proof.cost + 2e-6
    assert stopped.period.proof.gap > 0.01
