"""The planner as a controller, inside the simulator."""

import contextlib
import random
from collections.abc import Callable
from dataclasses import astuple, replace
from datetime import date, datetime, timedelta
from itertools import pairwise
from typing import Any

import pytest

import batteryornot.planner
from batteryornot.bill import Bank, Home, bill, surplus_rate
from batteryornot.equations import Carried
from batteryornot.forecast import SimilarDays
from batteryornot.home import Battery, HomeYear, Session
from batteryornot.meter import Step, read_meter
from batteryornot.outlook import Outlook, Priced, Schedule, Setting, Worth
from batteryornot.planner import (
    DISTANCES,
    HOURLY,
    MONTH_PLAN,
    NEXT_36_HOURS,
    Built,
    Known,
    NextPlan,
    PeriodPlan,
    Planner,
    Proof,
    SameAsYesterday,
    _inside,
    _moved,
    build,
)
from batteryornot.rules import DO_NOTHING, RULES, Rule, tune
from batteryornot.sim import (
    CAR_W,
    Action,
    Controller,
    View,
    after,
    charge_most,
    score,
    simulate,
)
from batteryornot.solver import Lin, NoPlan, Problem, Solution, total
from batteryornot.steps import Ahead, CarStay
from batteryornot.tariff import NetMetering, load

BATTERY = Battery(5000, 2500)
WEAR = 10_000
END = datetime(2026, 7, 1)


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


class Asked:
    """Keeps what another controller asks for."""

    def __init__(self, controller: Controller) -> None:
        self.controller = controller
        self.wishes: list[float] = []

    def decide(self, view: View) -> Action:
        action = self.controller.decide(view)
        self.wishes += (action.battery_wh, action.car_wh)
        return action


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
        self.new = self.kept = 0

    def decide(self, view: View) -> Action:
        action = self.planner.decide(view)
        assert -view.discharge_most_wh <= action.battery_wh <= view.charge_most_wh
        if view.grid:
            plan = self.planner.next
            self.kept += plan is None
            if plan:
                self.new += 1
                assert plan.proof.gap < 0.01
                assert plan.claim is (NEXT_36_HOURS if plan.inside and plan.covers else None)
        else:
            assert self.planner.next is None
        return action


@pytest.mark.parametrize(("tariff_id", "scheme"), CASES)
def test_the_planner_runs_across_a_month_end(tariff_id: str, scheme: str | None) -> None:
    here = setting(tariff_id, scheme)
    home = days_of(1, cuts=0.05, days=32)
    planner = Planner(here, SameAsYesterday())
    watched = Watched(planner)
    run = simulate(home, BATTERY, here.home.solar_w, From(28, watched))
    assert watched.new
    assert watched.kept
    assert planner.failures == 0
    assert run.corrections == 0
    assert run.missed_car_wh == 0 or not all(home.grid)
    assert planner.period
    assert planner.period.claim is MONTH_PLAN


@pytest.mark.parametrize(("tariff_id", "scheme"), CASES)
def test_with_a_perfect_forecast_the_planner_is_no_dearer_than_any_rule(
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
    assert planner.failures == 0
    assert planned <= best


def test_a_planned_charge_below_full_power_adds_all_that_is_missing() -> None:
    """Whatever the loss, and whatever is missing. Until 26 December 2026 a charge was rounded to
    the nearest watt-hour, while what it adds is rounded down. So it could add one too few.
    """
    for into in range(500, 1001):
        battery = Battery(5000, 5000, into=into)
        for missing in (1, 2, 3, 10, 249, 250, 1234, 2499):
            asked = _moved(missing / into)
            assert asked <= charge_most(battery, 5000 - missing, 60)
            assert after(battery, 5000 - missing, asked) == 5000
    # What it gives is rounded to the nearest. The simulator never lets it give more than it has.
    assert [_moved(kwh) for kwh in (0.0, -0.0014, -0.0016, -2.5)] == [0, -1, -2, -2500]
    # The solver is off by a little. That doesn't make another watt-hour.
    assert _moved(2.5 + 1e-7) == 2500


@pytest.mark.parametrize("forecast", [Known, SameAsYesterday, SimilarDays])
@pytest.mark.parametrize(("into", "short"), [(950, 0), (873, 1)])
def test_a_battery_that_the_planner_fills_gets_full(
    forecast: type[Known | SameAsYesterday | SimilarDays], into: int, short: int
) -> None:
    """Every hour uses 1.5 kWh, so each forecast is right, and the dear evening uses more than the
    battery holds. An hour at full power adds 2,375 watt-hours to the first battery. To the second
    it adds 2,182, and the plan counts half a watt-hour more. No other hour makes up for that.
    """
    here = setting("kerala-lt1", None)
    here = replace(here, battery=replace(here.battery, into=into))
    steps = 30 * 24
    home = replace(days_of(0), load=(1500,) * steps, sun=(0,) * steps, cars=())
    planner = Planner(here, Known(home, 0) if forecast is Known else forecast())
    asked = Asked(planner)
    run = simulate(home, here.battery, 0, From(28, asked))
    assert planner.failures == run.corrections == 0
    assert max(run.stored) == here.battery.capacity_wh - short
    # What it asks for is a whole number already, so the simulator has nothing to round.
    assert all(type(wish) is int for wish in asked.wishes)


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


@pytest.mark.parametrize(
    ("tariff_id", "scheme"),
    [
        ("bihar-ds2", "bihar-2018-any-hour"),
        pytest.param("kerala-lt1", "kerala-2025-net-billing", marks=pytest.mark.slow),
    ],
)
def test_the_future_never_changes_what_the_planner_asks_for(tariff_id: str, scheme: str) -> None:
    here = setting(tariff_id, scheme)
    check_no_look_ahead(lambda _: Planner(here, SameAsYesterday()), days_of(3, days=6))


def test_the_planner_runs_on_the_average_of_similar_days() -> None:
    here, home = setting("bihar-ds2", "bihar-2018-any-hour"), days_of(3, days=6)
    came = {car.arrive // 24 for car in home.cars}
    assert came
    assert set(range(5)) - came, "a day without a car is needed"
    planner = Planner(here, SimilarDays())
    run = simulate(home, BATTERY, 3000, planner)
    assert len(run.steps) == len(home.load)
    assert (planner.failures, run.missed_car_wh, run.corrections) == (0, 0, 0)
    assert all(0 <= level <= BATTERY.capacity_wh for level in run.stored)
    assert any(step.battery_wh for step in run.steps)
    plugged = {i for car in home.cars for i in range(car.arrive, car.leave)}
    for i, step in enumerate(run.steps):
        assert abs(step.battery_wh) <= BATTERY.power_w
        assert 0 <= step.car_wh <= (CAR_W if i in plugged else 0)
    check_no_look_ahead(lambda _: Planner(here, SimilarDays()), home)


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


def test_no_claim_that_cannot_be_shown() -> None:
    done = Proof(101.0, 100.0, complete=True, distance=0.02)
    assert done.gap == 1
    assert PeriodPlan(done, covers=True, picked={}, until=END, unit_worth=0.0).claim is MONTH_PLAN
    assert PeriodPlan(done, covers=False, picked={}, until=END, unit_worth=0.0).claim is None
    for proof in (
        replace(done, complete=False),
        replace(done, cost=103.0),
        # A plan below the bound would show that the bound is wrong.
        replace(done, cost=99.0),
    ):
        assert PeriodPlan(proof, covers=True, picked={}, until=END, unit_worth=0.0).claim is None
    month = PeriodPlan(done, covers=True, picked={}, until=END, unit_worth=0.0)
    assert NextPlan(done, month).claim is NEXT_36_HOURS
    assert NextPlan(done, None).claim is None
    assert NextPlan(done, month, covers=False).claim is None
    assert NextPlan(replace(done, complete=False), month).claim is None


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
    # No tariff in the project covers April 2027 yet, so this one is taken to go on.
    later = here.tariff.model_copy(update={"valid_to": date(2027, 12, 31)})
    here = replace(here, tariff=later)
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


class Stop(Exception):
    pass


def first_plan(planner: Planner, home: HomeYear, solar_w: int = 3000) -> Planner:
    """The planner after its first step."""

    class Once:
        def decide(self, view: View) -> Action:
            planner.decide(view)
            raise Stop

    with contextlib.suppress(Stop):
        simulate(home, BATTERY, solar_w, Once())
    return planner


def test_a_solve_that_stops_early_makes_no_claim_and_its_bound_still_holds() -> None:
    """This month takes a search. The first branch alone doesn't settle it."""
    here, home = setting("kerala-lt1", "kerala-2025-net-metering"), days_of(2)

    def month(nodes: int) -> Planner:
        return first_plan(Planner(here, Known(home, 3000), nodes=nodes), home)

    done, stopped, again = month(2000).period, month(1), month(1)
    assert done
    assert stopped.period
    assert done.claim is MONTH_PLAN
    assert stopped.period.claim is None
    assert stopped.unfinished
    # The same limit gives the same plan, however busy the computer is.
    assert stopped.period == again.period
    assert stopped.period.proof.bound <= done.proof.cost


LAST_DAY = 29 * 24


def one_tight_evening() -> HomeYear:
    """The car needs full power from 19:00 to 23:00, so this home stays at 4 kW only if the battery
    helps in three of these hours.
    """
    loads = [0] * LAST_DAY + [300] * 17 + [1220, 3900, 173, 1226, 1356, 717, 148]
    return HomeYear(
        "made up",
        datetime(2026, 6, 1),
        60,
        tuple(loads),
        (0,) * len(loads),
        (Session(LAST_DAY + 19, LAST_DAY + 23, 13_200),),
        (True,) * len(loads),
        ("everything",),
    )


def test_a_limit_is_kept_when_rounding_has_used_up_the_distance() -> None:
    here = replace(setting("bihar-ds2", None), wear=1.0)
    home = one_tight_evening()

    def run() -> tuple[list[Action], int]:
        planner, asked = Planner(here, Known(home, 0)), []

        class Watch:
            def decide(self, view: View) -> Action:
                asked.append(planner.decide(view))
                return asked[-1]

        done = simulate(home, BATTERY, 0, From(29, Watch()))
        return asked, max(step.imported_wh for step in done.steps[-6:])

    asked, peak = run()
    # Bihar bills each started kW.
    assert 3900 < peak <= 4000
    assert run() == (asked, peak)


def test_the_number_of_solves_in_a_step_has_a_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    here, solves = setting("bihar-ds2", "bihar-2018-any-hour"), 0
    real_solve, real_follow = Problem.solve, Outlook.follow

    def solve(self: Problem, *, nodes: int | None = None, gap: float = 1e-6) -> Solution:
        nonlocal solves
        solves += 1
        return replace(real_solve(self, nodes=nodes, gap=gap), cost=0.0)

    def follow(self: Outlook, schedule: Schedule) -> Priced:
        """Every new plan seems dearer than doing nothing, so every distance is tried."""
        return replace(real_follow(self, schedule), spent=1e6)

    monkeypatch.setattr(Problem, "solve", solve)
    monkeypatch.setattr(Outlook, "follow", follow)
    planner, most = Planner(here, SameAsYesterday()), 0

    class Counts:
        def decide(self, view: View) -> Action:
            nonlocal most
            before = solves
            action = planner.decide(view)
            most = max(most, solves - before)
            return action

    simulate(days_of(3, days=30), BATTERY, 3000, From(27, Counts()))
    # The month's least, the same at each distance, the next hours at each of theirs, and once
    # more without the slabs of the month.
    assert most == 1 + len(DISTANCES) + len(HOURLY) + 1


@pytest.mark.parametrize(("end", "need"), [(3, 1.0), (8, 13.4), (12, 20.0)])
def test_a_stay_past_the_end_of_the_hourly_plan_waits_only_for_what_is_planned(
    end: int, need: float
) -> None:
    """The month's plan gives the car 1 kWh in each hour. So energy that waits is not free. At step
    8 the last two hours can't take more than 6.6 kWh, so 13.4 can't wait.
    """
    home = HomeYear("m", datetime(2026, 6, 1), 60, (0,) * 24, (0,) * 24, (), (True,) * 24, ())
    run = simulate(home, BATTERY, 0, DO_NOTHING)
    run = replace(run, steps=tuple(replace(step, car_wh=1000) for step in run.steps))
    inside = _inside(CarStay(2, 10, 20.0), end, run)
    assert inside.leave == min(end, 10)
    assert inside.need == pytest.approx(need)


def test_the_planner_reads_its_solar_meter_like_the_simulator_in_cuts() -> None:
    here = setting("maharashtra-lt1b", "maharashtra-2019-net-metering")
    home = replace(days_of(4, cuts=0.3), cars=())
    home = replace(home, sun=tuple(2 * sun for sun in home.sun))
    planner = Planner(here, SameAsYesterday())
    generated: list[float] = []

    class Watch:
        def decide(self, view: View) -> Action:
            action = planner.decide(view)
            generated.append(planner._meter.generated)
            return action

    run = simulate(home, BATTERY, 3000, From(27, Watch()))
    assert sum(run.wasted) > 1000
    made = sum(s.solar_wh - lost for s, lost in zip(run.steps[:-1], run.wasted, strict=False))
    assert generated[-1] == pytest.approx(made / 1000)


def test_stored_energy_has_the_worth_of_the_energy_it_replaces() -> None:
    """The daily plan hands the hourly one a price for what is stored after 36 hours."""
    home = days_of(2)
    planner = first_plan(Planner(setting("kerala-lt1", None), Known(home, 0)), home, 0)
    assert planner._day
    prices = planner._day.price.values()
    assert all(price >= -1e-9 for price in prices)
    # The lowest price of a unit in Kerala is Rs 3 or so. A stored kWh saves up to a peak unit.
    assert 3 < max(prices) < 15


def test_the_month_is_planned_away_from_limits_when_that_costs_little() -> None:
    home = days_of(2)
    planner = first_plan(Planner(setting("kerala-lt1", None), Known(home, 0)), home, 0)
    assert planner.period
    assert planner.period.proof.distance == DISTANCES[0] == 0.05
    assert planner.period.claim is MONTH_PLAN


def test_the_first_plan_knows_what_the_month_will_cost() -> None:
    """With a perfect forecast. So the plan holds every car stay to come, and nothing twice."""
    here, home = setting("bihar-ds2", None), days_of(2, days=30)
    planner, expected = Planner(here, Known(home, 0)), list[float]()

    class Watch:
        def decide(self, view: View) -> Action:
            action = planner.decide(view)
            expected.append(planner.expected)
            return action

    run = simulate(home, BATTERY, 0, From(24, Watch()))
    paid = score(run, here.home, here.tariff, WEAR).total / 100
    before = run.steps[: 24 * 24]
    assert not any(step.battery_wh for step in before)
    assert expected[0] - 2 <= paid <= expected[0] + 0.01
    # Wear moves from what is expected to what was paid. Nothing else may make a plan dearer.
    assert all(later <= now + 1e-6 for now, later in pairwise(expected))


def test_the_hourly_plan_keeps_the_slabs_of_the_month_and_covers_36_hours(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    home, made = days_of(2), list[Built]()
    real = batteryornot.planner.build

    def build(*args: Any, **kwargs: Any) -> Built:
        made.append(real(*args, **kwargs))
        return made[-1]

    monkeypatch.setattr(batteryornot.planner, "build", build)
    planner = first_plan(Planner(setting("kerala-lt1", None), Known(home, 0)), home, 0)
    hourly = made[-1]
    assert len(hourly.moves.car) == 36
    assert planner.period
    picked = planner.period.picked[date(2026, 6, 1)]
    assert sum(picked.values()) >= 2
    for name, switch in hourly.months[0].choices:
        [column] = switch.terms
        held = hourly.problem.low[column], hourly.problem.high[column]
        assert held == (picked[name], picked[name])


def test_every_day_has_a_new_plan() -> None:
    home, days = days_of(2), list[datetime]()
    planner = Planner(setting("bihar-ds2", None), SameAsYesterday())

    class Watch:
        def decide(self, view: View) -> Action:
            action = planner.decide(view)
            assert planner._day
            days.append(planner._day.start)
            return action

    simulate(home, BATTERY, 0, From(26, Watch()))
    assert [day.day for day in days] == [27 + i // 24 for i in range(96)]


def test_credit_and_left_over_units_go_into_the_next_plan() -> None:
    """If the equations left the credit out, their bound would be above the price of the plan."""
    home = replace(days_of(6, days=61), cars=())
    home = replace(
        home, load=tuple(wh // 8 for wh in home.load), sun=tuple(2 * s for s in home.sun)
    )
    for scheme, tariff_id in (
        ("kerala-2025-net-billing", "kerala-lt1"),
        ("maharashtra-2019-net-metering", "maharashtra-lt1b"),
    ):
        here = setting(tariff_id, scheme)
        planner = Planner(here, Known(home, 3000))

        class Watch:
            def __init__(self, planner: Planner) -> None:
                self.planner = planner

            def decide(self, view: View) -> Action:
                if len(view.past) > 30 * 24:
                    raise Stop
                return self.planner.decide(view)

        with contextlib.suppress(Stop):
            simulate(home, BATTERY, 3000, From(30, Watch(planner)))
        assert planner.period
        assert planner.period.claim is MONTH_PLAN
        if planner.bank.wh:
            [scheme_used] = [s for s in here.tariff.solar if s.id == scheme]
            assert isinstance(scheme_used, NetMetering)
            assert planner._worth().units * 10_000 == surplus_rate(here.home, scheme_used)
        else:
            assert planner.bank.paise > 0


def no_plan(self: Problem, **_: Any) -> Solution:
    raise NoPlan


@pytest.mark.parametrize(("tariff_id", "scheme"), CASES[::3])
def test_without_a_solver_the_best_simple_rule_stands_in(
    monkeypatch: pytest.MonkeyPatch, tariff_id: str, scheme: str | None
) -> None:
    monkeypatch.setattr(Problem, "solve", no_plan)
    here, home = setting(tariff_id, scheme), days_of(2)
    planner = Planner(here, Known(home, here.home.solar_w))

    def cost(controller: Controller) -> int:
        run = simulate(home, BATTERY, here.home.solar_w, From(27, controller))
        return score(run, here.home, here.tariff, WEAR).total

    planned = cost(planner)
    assert planned <= min(cost(rule) for rule in RULES if scheme or not rule.export)
    assert planned < cost(DO_NOTHING)
    assert planner.failures == 72
    assert planner.period is None
    assert planner.next is None


def test_a_claim_ends_with_its_month(monkeypatch: pytest.MonkeyPatch) -> None:
    here = setting("kerala-lt1", None)
    home = days_of(1, days=32)
    grid = list(home.grid)
    # A cut right at the first step of July, when the planner returns at once without a new plan.
    grid[30 * 24] = False
    home = replace(home, grid=tuple(grid), cars=())
    planner = Planner(here, SameAsYesterday())

    class Watch:
        def decide(self, view: View) -> Action:
            step = len(view.past)
            action = planner.decide(view)
            if step < 30 * 24:
                assert planner.period
                assert planner.period.claim is MONTH_PLAN
            elif step == 30 * 24:
                # June's claim must not carry into July, though the cut gave July no new plan yet.
                assert planner.period is None
                assert planner.next is None
            else:
                # From the next step July is planned as usual.
                assert planner.period
                assert planner.period.claim is MONTH_PLAN
            return action

    simulate(home, BATTERY, 0, From(29, Watch()))


def test_no_hourly_claim_once_the_month_plan_is_dropped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(batteryornot.planner, "_hold", lambda *_: False)
    home, planner = days_of(2), Planner(setting("bihar-ds2", None), SameAsYesterday())
    seen = []

    class Watch:
        def decide(self, view: View) -> Action:
            action = planner.decide(view)
            if view.grid:
                seen.append(planner.next)
            return action

    simulate(home, BATTERY, 0, From(29, Watch()))
    assert planner.released == 24
    assert planner.failures == 0
    # The slab couldn't be kept, so no 36-hour plan is inside a month plan or makes a claim.
    made = [plan for plan in seen if plan is not None]
    assert made
    assert all(plan.inside is None and plan.claim is None for plan in made)


def test_a_battery_below_its_reserve_is_planned_as_it_works() -> None:
    """After a cut it must fill up to the reserve before it gives anything."""
    here = replace(setting("kerala-lt1", None), battery=Battery(5000, 2500, keep_wh=2000))
    here = replace(here, wear=0.5)
    built = build(
        here,
        [Ahead(datetime(2026, 6, 30, h), 60, 0.5, 0.0) for h in range(12, 24)],
        [],
        Lin(const=1.0),
        Carried(),
        {},
        Worth(0.0, 0.0),
    )
    # A stored unit is worth much here, so the plan would like to use the 1 kWh that is left.
    built.problem.cost(total(list(built.moves.discharge)) * -100.0)
    found = built.problem.solve()
    given = [found[d] for d in built.moves.discharge]
    levels = [found[level] for level in built.moves.stored]
    assert sum(given) > 1
    for i, amount in enumerate(given):
        assert amount < 1e-6 or levels[i + 1] >= 2 - 1e-6


@pytest.mark.parametrize(
    ("tariff_id", "scheme", "seed"),
    [
        pytest.param(*case, seed, marks=[pytest.mark.slow] if seed > 2 else [])
        for case in CASES
        for seed in range(2, 8)
    ],
)
def test_a_whole_month_is_planned_to_within_two_rupees_of_the_least(
    tariff_id: str, scheme: str | None, seed: int
) -> None:
    here, home = setting(tariff_id, scheme), days_of(seed)
    solar_w = here.home.solar_w
    planner = first_plan(Planner(here, Known(home, solar_w)), home, solar_w)
    assert planner.period
    assert 0 <= planner.period.proof.gap <= 2
    assert planner.period.claim is MONTH_PLAN
    assert planner.period.until == END


def test_the_next_month_is_planned_too_in_the_last_days_of_a_month() -> None:
    home, until = days_of(2, days=61), dict[int, datetime]()
    planner = Planner(setting("bihar-ds2", None), SameAsYesterday())

    class Watch:
        def decide(self, view: View) -> Action:
            if len(view.past) == 30 * 24:
                raise Stop
            action = planner.decide(view)
            assert planner.period
            until[view.now.day] = planner.period.until
            return action

    with contextlib.suppress(Stop):
        simulate(home, BATTERY, 0, From(26, Watch()))
    july, august = datetime(2026, 7, 1), datetime(2026, 8, 1)
    assert until == {27: july, 28: july, 29: august, 30: august}
