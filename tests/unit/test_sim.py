import contextlib
import math
import random
from collections.abc import Callable
from dataclasses import fields, replace
from datetime import datetime, timedelta
from functools import cache

import pytest

from batteryornot.bill import Home
from batteryornot.home import NO_BATTERY, Battery, HomeYear, Session
from batteryornot.rules import DO_NOTHING, EVENINGS, FILLS, RULES, Rule, hours
from batteryornot.sim import (
    Action,
    CarView,
    Controller,
    History,
    Run,
    View,
    score,
    simulate,
    wear_cost,
)
from batteryornot.tariff import load

BATTERY = Battery(5000, 2500, keep_wh=500)
DAYS = 30


def random_home(
    seed: int,
    *,
    cuts: float = 0.05,
    minutes: int = 60,
    days: int = DAYS,
    load: int = 3000,
    sun: int = 1000,
) -> HomeYear:
    rng = random.Random(seed)
    per_day = 24 * 60 // minutes
    steps = days * per_day
    cars, at = [], 0
    while True:
        arrive = at + rng.randrange(1, per_day)
        leave = arrive + rng.randrange(1, per_day)
        if leave > steps:
            break
        cars.append(Session(arrive, leave, rng.randrange(20_000)))
        at = leave
    return HomeYear(
        f"home {seed}",
        datetime(2026, 6, 1),
        minutes,
        tuple(rng.randrange(load) for _ in range(steps)),
        tuple(
            rng.randrange(sun) if 6 <= i % per_day * 24 // per_day < 18 else 0 for i in range(steps)
        ),
        tuple(cars),
        tuple(rng.random() >= cuts for _ in range(steps)),
        ("everything",),
    )


ALL_RULES = [o for rule in RULES for o in hours(rule)[::3]] + [
    Rule("waits", battery=True, car_from=120, give=EVENINGS[3], fill=FILLS[0], export=True)
]


class Wild:
    """Asks for things at random, most of them impossible."""

    def __init__(self) -> None:
        self.rng = random.Random(9)

    def decide(self, view: View) -> Action:
        return Action(self.rng.randrange(-9000, 9000), self.rng.randrange(-9000, 9000))


class Seen(Exception):
    """Enough steps have been recorded."""


class Recorder:
    """Keeps everything a controller was shown, and what it decided, up to a step."""

    def __init__(self, inner: Controller, last: int) -> None:
        self.inner = inner
        self.last = last
        self.seen: list[object] = []

    def decide(self, view: View) -> Action:
        shown = [getattr(view, f.name) for f in fields(view) if f.name != "past"]
        action = self.inner.decide(view)
        self.seen.append((shown, view.past[-1:], len(view.past), action))
        if len(self.seen) > self.last:
            raise Seen
        return action


def record(make: Callable[[HomeYear], Controller], home: HomeYear, last: int) -> list[object]:
    recorder = Recorder(make(home), last)
    with contextlib.suppress(Seen):
        simulate(home, BATTERY, 3000, recorder)
    return recorder.seen


TWO_MONTHS = random_home(1, days=61, load=1000)
"""About 360 units a month, so its months end between the limits of 250 and 500."""
CUTS = [*range(0, len(TWO_MONTHS.load) - 1, 5), len(TWO_MONTHS.load) - 2]
"""5 and the 168 hours of a week share no factor, so the cuts fall on every hour of the week."""


@cache
def future(use: int, sun: int) -> HomeYear:
    return random_home(use + sun, cuts=0.3, days=61, load=use, sun=sun)


FUTURES = (future(100, 50), future(8000, 3000))
"""A dark one with almost no use, and a bright one with far more use than the home ever had."""


def with_another_future(home: HomeYear, cut: int, other: HomeYear) -> HomeYear:
    """The same home up to and including the step at cut, and a different one after it.

    It has another id, so that nothing planned for the first home can be looked up.
    """
    keep = [car for car in home.cars if car.arrive <= cut]
    end = max(cut + 1, keep[-1].leave if keep else 0)
    return replace(
        home,
        id=f"{home.id} until {cut}, then {other.id}",
        load=home.load[: cut + 1] + other.load[cut + 1 :],
        sun=home.sun[: cut + 1] + other.sun[cut + 1 :],
        grid=home.grid[: cut + 1] + other.grid[cut + 1 :],
        cars=(*keep, *(car for car in other.cars if car.arrive >= end)),
    )


def check_no_look_ahead(make: Callable[[HomeYear], Controller]) -> None:
    """A controller that keeps a plan in a module, under something all the homes share, gets past
    this. No test that only runs a controller can rule that out.
    """
    whole = record(make, TWO_MONTHS, len(TWO_MONTHS.load))
    for cut in CUTS:
        for other in FUTURES:
            changed = with_another_future(TWO_MONTHS, cut, other)
            assert record(make, changed, cut) == whole[: cut + 1]


def test_the_futures_are_far_apart() -> None:
    assert {cut % 168 for cut in CUTS} == set(range(168))
    june = 30 * 24
    small, large = (with_another_future(TWO_MONTHS, 17, other) for other in FUTURES)
    for part in (slice(0, june), slice(june, None)):
        low, middle, high = (sum(h.load[part]) / 1000 for h in (small, TWO_MONTHS, large))
        assert low < 250 < middle < 500 < 1000 < high
        dark, middle, bright = (sum(h.sun[part]) / 1000 for h in (small, TWO_MONTHS, large))
        assert dark < 100 < middle < 250 < bright
    assert max(large.load) > 5 * max(TWO_MONTHS.load) > 5 * max(small.load[18:])


REPRESENTATIVE = [
    DO_NOTHING,
    Rule("later", car_from=120, spread_car=True, draw_most_w=2000),
    Rule("sun", battery=True, feeds_car=False),
    Rule("export", battery=True, give=EVENINGS[3], export=True, car_from=120),
    Rule("fill", battery=True, give=EVENINGS[0], fill=FILLS[0], fill_to_percent=50),
    Rule("held", battery=True, give=EVENINGS[0], fill=FILLS[2], draw_most_w=3000),
    Rule("watch", battery=True, give=EVENINGS[4], fill=FILLS[1], export=True, units=250),
    Rule("net", battery=True, give=EVENINGS[4], fill=FILLS[1], units=100, net_units=True),
]


@pytest.mark.parametrize("rule", REPRESENTATIVE, ids=lambda rule: rule.name)
def test_the_future_never_changes_a_present_decision(rule: Rule) -> None:
    check_no_look_ahead(lambda home: rule)


def test_the_future_never_changes_what_is_shown() -> None:
    check_no_look_ahead(lambda home: Wild())


class Cheat:
    """Knows the whole of its home, and lets one fact about the future slip into its requests."""

    def __init__(self, home: HomeYear, fact: Callable[[HomeYear, int], int]) -> None:
        self.home = home
        self.fact = fact

    def decide(self, view: View) -> Action:
        return Action(self.fact(self.home, len(view.past)), 0)


def load_ahead(steps: int) -> Callable[[HomeYear, int], int]:
    return lambda home, now: int(home.load[min(now + steps, len(home.load) - 1)] > 500)


def sun_after_noon(home: HomeYear, now: int) -> int:
    return home.sun[now + 1] if now % 24 == 12 else 0


def month_ends_above(units: int) -> Callable[[HomeYear, int], int]:
    def fact(home: HomeYear, now: int) -> int:
        june = 30 * 24
        month = home.load[:june] if now < june else home.load[june:]
        return int(sum(month) > units * 1000)

    return fact


def next_arrival_at_eight(home: HomeYear, now: int) -> int:
    later = [car.arrive for car in home.cars if car.arrive > now]
    return later[0] if later and now % 24 == 8 else 0


def share_of_highest_load(home: HomeYear, now: int) -> int:
    return 1000 * home.load[now] // max(home.load)


def load_ahead_for_a_while(home: HomeYear, now: int) -> int:
    return load_ahead(1)(home, now) if 490 <= now < 700 else 0


def load_ahead_once_a_week(day: int) -> Callable[[HomeYear, int], int]:
    """At 18:00 on one day of the week. The home starts on a Monday."""
    return lambda home, now: load_ahead(1)(home, now) if now % 168 == day * 24 + 18 else 0


def month_makes_more_sun_than(units: int) -> Callable[[HomeYear, int], int]:
    def fact(home: HomeYear, now: int) -> int:
        june = 30 * 24
        month = home.sun[:june] if now < june else home.sun[june:]
        return int(sum(month) > units * 1000)

    return fact


PLANS: dict[str, tuple[int, ...]] = {}


def planned_before(home: HomeYear, now: int) -> int:
    return PLANS.setdefault(home.id, home.load[1:] + home.load[:1])[now]


CHEATS = {
    "load one hour ahead": load_ahead(1),
    "load a day ahead": load_ahead(24),
    "next hour's sun, only at noon": sun_after_noon,
    "month ends above 250": month_ends_above(250),
    "month ends above 500": month_ends_above(500),
    "month ends above 1,000": month_ends_above(1000),
    "next arrival, only at 08:00": next_arrival_at_eight,
    "load over the highest of all": share_of_highest_load,
    "next load, in steps 490 to 699": load_ahead_for_a_while,
    "next load, only on Mondays at 18:00": load_ahead_once_a_week(0),
    "next load, only on Sundays at 18:00": load_ahead_once_a_week(6),
    "month makes more than 100 units of sun": month_makes_more_sun_than(100),
    "month makes more than 250 units of sun": month_makes_more_sun_than(250),
    "a plan kept by the home's id": planned_before,
}


@pytest.mark.parametrize("name", CHEATS)
def test_a_controller_that_looks_ahead_is_caught(name: str) -> None:
    with pytest.raises(AssertionError):
        check_no_look_ahead(lambda home: Cheat(home, CHEATS[name]))


def test_a_controller_that_uses_only_the_present_is_not_blamed() -> None:
    check_no_look_ahead(lambda home: Cheat(home, load_ahead(0)))


def test_a_controller_sees_finished_steps_only() -> None:
    home = random_home(7)
    counts = []

    class Looks(Idle):
        def decide(self, view: View) -> Action:
            assert len(view.past) == (view.now - home.start) // timedelta(hours=1)
            assert all(step.start < view.now for step in view.past)
            with pytest.raises(IndexError):
                view.past[len(view.past)]
            counts.append(len(view.past))
            return Action(500, 0)

    run = simulate(home, BATTERY, 3000, Looks())
    assert counts == list(range(len(home.load)))
    # A view holds plain amounts and finished steps. None of them leads back to the home.
    kept: list[View] = []

    class Keeps(Idle):
        def decide(self, view: View) -> Action:
            kept.append(view)
            return Action(500, 0)

    assert simulate(home, BATTERY, 3000, Keeps()).steps == run.steps
    plain = (int, bool, datetime, CarView, History, type(None))
    assert all(isinstance(getattr(kept[-1], f.name), plain) for f in fields(View))
    assert vars(kept[-1].past).keys() == {"_steps"}
    assert tuple(kept[-1].past) == run.steps


def rewrite(thing: object, **values: int) -> None:
    """Both ways to change a frozen object."""
    for name, value in values.items():
        vars(thing)[name] = value
        object.__setattr__(thing, name, value)


class Meddler:
    """Rewrites everything it was shown, and drops steps from the past."""

    def __init__(self, inner: Controller) -> None:
        self.inner = inner

    def decide(self, view: View) -> Action:
        action = self.inner.decide(view)
        for step in view.past[-2:]:
            rewrite(step, imported_wh=0, exported_wh=9999, battery_wh=0, car_wh=0, load_wh=0)
        if view.car:
            rewrite(view.car, must_wh=0, most_wh=0, need_wh=0)
        rewrite(view, load_wh=0, charge_most_wh=0, discharge_most_wh=0, stored_wh=0, grid=False)
        rewrite(view, month_taken_wh=0, month_sent_wh=0)
        if len(view.past) % 100 == 99:
            view.past._steps.clear()  # type: ignore[attr-defined]
        return action


@pytest.mark.parametrize("rule", [Rule("sun", battery=True), Rule("late", car_from=120)])
def test_a_controller_that_rewrites_what_it_sees_changes_nothing(rule: Rule) -> None:
    home = random_home(7)
    assert simulate(home, BATTERY, 3000, Meddler(rule)) == simulate(home, BATTERY, 3000, rule)


def check_energy(run: Run, battery: Battery) -> None:
    power = battery.power_w * run.home.minutes // 60
    for i, step in enumerate(run.steps):
        charge, discharge = max(step.battery_wh, 0), max(-step.battery_wh, 0)
        used = step.load_wh - run.unserved[i] + step.car_wh + charge
        assert (
            used + step.exported_wh + run.wasted[i] == step.solar_wh + step.imported_wh + discharge
        )
        assert 0 <= run.stored[i + 1] <= battery.capacity_wh
        gain = run.stored[i + 1] - run.stored[i]
        assert gain * 1000 <= charge * battery.into or discharge
        assert -gain * battery.out_of >= discharge * 1000 or charge
        assert charge <= power and discharge <= power
        assert 0 <= step.car_wh <= 3300 * run.home.minutes // 60
        assert not (step.imported_wh and step.exported_wh)
        if step.grid:
            assert run.unserved[i] == run.wasted[i] == 0
            assert run.stored[i + 1] >= min(battery.keep_wh, run.stored[i])
        else:
            assert step.imported_wh == step.exported_wh == step.car_wh == 0


@pytest.mark.parametrize(
    "battery", [BATTERY, NO_BATTERY, Battery(2000, 6000, into=1000, out_of=900)]
)
@pytest.mark.parametrize("minutes", [60, 15])
def test_energy_adds_up_and_limits_hold(battery: Battery, minutes: int) -> None:
    home = random_home(4, minutes=minutes)
    for controller in (Wild(), *ALL_RULES[::40], ALL_RULES[-1]):
        run = simulate(home, battery, 3000, controller)
        check_energy(run, battery)
        need = sum(car.need_wh for car in home.cars)
        assert sum(step.car_wh for step in run.steps) + run.missed_car_wh == need


def test_rules_never_ask_for_the_impossible() -> None:
    for cuts in (0, 0.1):
        home = random_home(5, cuts=cuts)
        assert all(simulate(home, BATTERY, 3000, rule).corrections == 0 for rule in ALL_RULES)


class Asks:
    def __init__(self, *actions: Action) -> None:
        self.actions = actions

    def decide(self, view: View) -> Action:
        return self.actions[len(view.past)] if len(view.past) < len(self.actions) else Action()


def test_requests_that_change_are_counted() -> None:
    home = flat_home(())
    home = replace(home, grid=(True, True, True, True, False, False, *home.grid[6:]))
    asked = (
        Action(2500, 0),  # as much as it can take
        Action(2501, 0),  # 1 Wh too much
        Action(0, 5),  # there is no car
        Action(-100.0, 0),  # a whole number of Wh, whatever its type
        Action(300, 0),  # a cut decides for itself
        Action(),  # nothing was asked in this one
        Action(-99.6, 0),  # part of a Wh
    )
    run = simulate(home, BATTERY, 0, Asks(*asked))
    assert run.corrections == 4
    assert [step.battery_wh for step in run.steps[:4]] == [2500, 2500, 0, -100]
    assert run.steps[6].battery_wh == -100
    for bad in (math.nan, math.inf, None, "100"):
        with pytest.raises(ValueError, match="a controller asked for"):
            simulate(home, BATTERY, 0, Asks(Action(bad)))  # type: ignore[arg-type]


def flat_home(cars: tuple[Session, ...], load: int = 500, sun: int = 0, days: int = 30) -> HomeYear:
    n = days * 24
    start = datetime(2026, 6, 1)
    return HomeYear("flat", start, 60, (load,) * n, (sun,) * n, cars, (True,) * n, ("everything",))


class Idle:
    def decide(self, view: View) -> Action:
        return Action()


def test_the_car_is_ready_in_time_even_if_the_controller_forgets_it() -> None:
    home = flat_home((Session(18, 30, 7000), Session(40, 42, 9000)))
    run = simulate(home, NO_BATTERY, 0, Idle())
    car = [step.car_wh for step in run.steps]
    assert car[18:30] == [0] * 9 + [400, 3300, 3300]
    assert car[40:42] == [3300, 3300]
    assert run.missed_car_wh == 2400


def test_the_car_waits_for_its_hour() -> None:
    run = simulate(flat_home((Session(18, 31, 7000),)), NO_BATTERY, 0, Rule("later", car_from=0))
    assert [i for i, step in enumerate(run.steps) if step.car_wh] == [24, 25, 26]


def test_export_rule_empties_the_battery_and_the_others_only_serve_the_home() -> None:
    home = flat_home((), load=500)
    for export, exported in ((True, 2000), (False, 0)):
        rule = Rule("x", battery=True, give=(18 * 60, 24 * 60), export=export, fill=(0, 360))
        run = simulate(home, Battery(5000, 2500), 0, rule)
        assert run.steps[18].exported_wh == exported


def test_a_cut_is_served_from_the_reserve() -> None:
    home = flat_home((), load=800)
    home = replace(home, grid=(True,) * 24 + (False,) * 3 + (True,) * (len(home.grid) - 27))
    rule = Rule("fill", battery=True, give=(17 * 60, 24 * 60), fill=(0, 360))
    run = simulate(home, Battery(5000, 2500, keep_wh=1000), 0, rule)
    assert 1000 <= run.stored[24] < 1010
    assert run.unserved[24] == 0
    # Each step may lose up to 1 Wh to rounding.
    served = 800 * 3 - sum(run.unserved[24:27])
    assert 0 <= run.stored[24] * 95 // 100 - served <= 3
    assert simulate(home, NO_BATTERY, 0, rule).unserved[24:27] == (800, 800, 800)


def test_score_is_the_bills_plus_wear() -> None:
    home = flat_home((), load=500)
    fill = Rule("fill", battery=True, give=(17 * 60, 24 * 60), fill=(540, 1020))
    run = simulate(home, Battery(5000, 2500), 0, fill)
    tariff = load("bihar-ds2")
    result = score(run, Home("single_phase", 3000, on_time_of_day=True), tariff, 40_000)
    assert result.wear_paise == round(run.discharged_wh * 0.4)
    assert result.missed_car_paise == 0
    assert result.total == result.bill.total + result.wear_paise
    assert sum(b.billed_wh for b in result.bill.bills) == sum(s.imported_wh for s in run.steps)


def test_steps_keep_their_place_in_time() -> None:
    run = simulate(random_home(6, minutes=15), BATTERY, 3000, Idle())
    gaps = {b.start - a.start for a, b in zip(run.steps, run.steps[1:], strict=False)}
    assert gaps == {timedelta(minutes=15)}


def test_solar_made_is_passed_to_the_bill_without_what_a_cut_wasted() -> None:
    home = flat_home((), load=100, sun=500)
    home = replace(home, grid=(False, *home.grid[1:]))
    run = simulate(home, NO_BATTERY, 2000, Idle())
    assert run.wasted[0] == 1000
    month = run.months(load("kerala-lt1"))[0]
    assert month.generated == 1000 * (len(home.load) - 1)
    assert month.used == 100 * (len(home.load) - 1)


def test_the_battery_starts_empty_and_loses_energy_both_ways() -> None:
    run = simulate(flat_home(()), Battery(5000, 2500), 0, Asks(Action(-500), Action(2000)))
    assert run.stored[:3] == (0, 0, 1900)
    run = simulate(flat_home(()), Battery(5000, 2500), 0, Asks(Action(2000), Action(-950)))
    assert run.stored[:3] == (0, 1900, 900)


def test_a_cut_before_the_car_leaves_can_leave_it_short() -> None:
    home = flat_home((Session(18, 22, 7000),))
    home = replace(home, grid=(*home.grid[:20], False, False, *home.grid[22:]))
    assert simulate(home, NO_BATTERY, 0, DO_NOTHING).missed_car_wh == 400
    assert simulate(home, NO_BATTERY, 0, Idle()).missed_car_wh == 7000 - 400


def test_what_the_car_misses_has_a_price() -> None:
    home = flat_home((Session(18, 20, 9000),))
    run = simulate(home, NO_BATTERY, 0, DO_NOTHING)
    assert run.missed_car_wh == 2400
    result = score(run, Home("single_phase", 3000, on_time_of_day=True), load("bihar-ds2"), 40_000)
    # 2.4 kWh at Rs 25.
    assert result.missed_car_paise == 6000
    assert result.total == result.bill.total + 6000


def test_a_session_that_ends_with_the_year_is_counted_too() -> None:
    last = 30 * 24
    home = flat_home((Session(last - 1, last, 5000),))
    assert simulate(home, NO_BATTERY, 0, DO_NOTHING).missed_car_wh == 5000 - 3300


def test_wear_counts_what_the_battery_gives_in_a_cut() -> None:
    home = flat_home((), load=800)
    home = replace(home, grid=(True, False, *home.grid[2:]))
    run = simulate(home, Battery(5000, 2500), 0, Asks(Action(2000)))
    assert run.discharged_wh == 800
    assert wear_cost(run.discharged_wh, 40_000) == 320


def test_a_partly_filled_battery_still_takes_spare_sun() -> None:
    home = flat_home((), load=100, sun=500)
    rule = Rule("half", battery=True, give=(1200, 1380), fill=(0, 240), fill_to_percent=50)
    run = simulate(home, Battery(8000, 2000), 3000, rule)
    assert run.steps[0].battery_wh == 2000
    assert run.steps[3].battery_wh == 1400
    assert run.steps[3].imported_wh == 0
    night = simulate(replace(home, sun=(0,) * len(home.sun)), Battery(8000, 2000), 3000, rule)
    assert max(night.stored) == 4000


@pytest.mark.parametrize("minutes", [60, 30, 15])
@pytest.mark.parametrize("percent", [100, 75, 50, 25])
def test_a_full_battery_buys_nothing_more(minutes: int, percent: int) -> None:
    """Nor does one that is as full as it was told to be. Until 26 December 2026 such a battery
    stayed one watt-hour short, and bought another in every step.
    """
    home = replace(flat_home((), load=400), minutes=minutes)
    rule = Rule("fills", battery=True, give=(0, 0), fill=(0, 1440), fill_to_percent=percent)
    for battery in (
        Battery(5000, 2500),
        Battery(6080, 3200),
        Battery(3001, 1500, into=901),
        Battery(999, 5000, into=873),
        Battery(13_501, 700, into=1000),
    ):
        run = simulate(home, battery, 0, rule)
        full = battery.capacity_wh * percent // 100
        reached = run.stored.index(full)
        assert all(step.battery_wh > 0 for step in run.steps[:reached])
        assert all(step.battery_wh == 0 for step in run.steps[reached:])
        assert all(step.imported_wh == 400 for step in run.steps[reached:])


@pytest.mark.parametrize("minutes", [60, 30, 15])
def test_spare_sun_fills_a_battery_to_the_last_watt_hour(minutes: int) -> None:
    home = replace(flat_home((), load=100, sun=300), minutes=minutes)
    for battery in (Battery(5000, 2500), Battery(3001, 1500, into=901)):
        run = simulate(home, battery, 1000, Rule("sun", battery=True))
        reached = run.stored.index(battery.capacity_wh)
        assert all(step.battery_wh == 200 for step in run.steps[: reached - 1])
        assert all(step.exported_wh == 200 for step in run.steps[reached:])


def test_a_draw_limit_slows_the_car_and_calls_on_the_battery() -> None:
    home = flat_home((Session(18, 31, 7000),), load=1500)
    rule = Rule("held", battery=True, give=(0, 60), fill=(540, 1020), draw_most_w=2000)
    run = simulate(home, Battery(5000, 2500), 0, rule)
    assert max(step.imported_wh for step in run.steps[:28]) == 2000
    assert run.missed_car_wh == 0
    assert [step.car_wh for step in run.steps[18:22]] == [500] * 4
    peak = replace(home, cars=(), load=(*home.load[:18], 3000, *home.load[19:]))
    assert simulate(peak, Battery(5000, 2500), 0, rule).steps[18].battery_wh == -1000


def test_a_spread_car_charges_evenly() -> None:
    home = flat_home((Session(18, 28, 7000),))
    run = simulate(home, NO_BATTERY, 0, Rule("even", spread_car=True))
    assert [step.car_wh for step in run.steps[18:28]] == [700] * 10


def test_a_battery_that_never_feeds_the_car() -> None:
    home = flat_home((Session(18, 20, 6600),), load=400)
    for feeds, given in ((True, 2500), (False, 400)):
        rule = Rule("x", battery=True, give=(1080, 1320), fill=(0, 360), feeds_car=feeds)
        assert simulate(home, Battery(5000, 2500), 0, rule).steps[18].battery_wh == -given


def test_a_rule_that_watches_the_month_uses_its_pace_so_far() -> None:
    # 500 Wh an hour is 360 units a month.
    home = flat_home((), load=500)
    window = (1080, 1200)
    for units, fills in ((300, True), (400, False)):
        rule = Rule("w", battery=True, give=window, fill=(540, 660), export=True, units=units)
        run = simulate(home, Battery(5000, 2500), 0, rule)
        assert (max(run.stored) > 0) == fills
        assert sum(step.exported_wh for step in run.steps) == 0
    # With spare sun it exports in the evening for as long as the month stays low.
    sunny = replace(home, sun=tuple(800 if 9 <= i % 24 < 15 else 0 for i in range(720)))
    for units, exports in ((300, True), (50, False)):
        rule = Rule("w", battery=True, give=window, fill=(540, 660), export=True, units=units)
        run = simulate(sunny, Battery(5000, 2500), 2000, rule)
        evening = sum(s.exported_wh for i, s in enumerate(run.steps) if i % 24 == 18)
        assert (evening > 0) == exports


def test_a_rule_can_watch_units_taken_less_units_sent() -> None:
    # 420 units taken a month and 558 sent.
    sun = tuple(3000 if 9 <= i % 24 < 18 else 0 for i in range(720))
    home = flat_home((), load=1000 * 14 // 15)
    home = replace(home, sun=sun)
    for net, fills in ((False, True), (True, False)):
        rule = Rule("w", True, None, give=(1140, 1200), fill=(0, 300), units=100, net_units=net)
        run = simulate(home, Battery(5000, 2500), 1000, rule)
        at_night = [s.battery_wh for i, s in enumerate(run.steps) if i > 48 and i % 24 < 5]
        assert (max(at_night) > 0) == fills


def test_the_month_so_far_is_what_the_meter_says() -> None:
    home = random_home(8, days=61)
    seen: list[tuple[datetime, int, int]] = []

    class Reads(Idle):
        def decide(self, view: View) -> Action:
            seen.append((view.now, view.month_taken_wh, view.month_sent_wh))
            return Action()

    run = simulate(home, NO_BATTERY, 3000, Reads())
    for index in (0, 5, 719, 720, 721, 1463):
        at = seen[index][0]
        month = [s for s in run.steps[:index] if s.start.month == at.month]
        assert seen[index][1:] == (
            sum(s.imported_wh for s in month),
            sum(s.exported_wh for s in month),
        )
