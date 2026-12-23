import random
from collections.abc import Callable
from dataclasses import fields, replace
from datetime import datetime, timedelta

import pytest

from batteryornot.bill import Home
from batteryornot.home import NO_BATTERY, Battery, HomeYear, Session
from batteryornot.rules import EVENINGS, FILLS, RULES, Rule, choices
from batteryornot.sim import Action, Controller, Run, View, score, simulate
from batteryornot.tariff import load

BATTERY = Battery(5000, 2500, keep_wh=500)
DAYS = 30


def random_home(seed: int, *, cuts: float = 0.05, minutes: int = 60) -> HomeYear:
    rng = random.Random(seed)
    per_day = 24 * 60 // minutes
    steps = DAYS * per_day
    cars, at = [], 0
    while True:
        arrive = at + rng.randrange(1, per_day)
        leave = arrive + rng.randrange(1, per_day)
        if leave > steps:
            break
        cars.append(Session(arrive, leave, rng.randrange(20_000)))
        at = leave
    return HomeYear(
        "test",
        datetime(2026, 6, 1),
        minutes,
        tuple(rng.randrange(3000) for _ in range(steps)),
        tuple(
            rng.randrange(1000) if 6 <= i % per_day * 24 // per_day < 18 else 0
            for i in range(steps)
        ),
        tuple(cars),
        tuple(rng.random() >= cuts for _ in range(steps)),
        ("everything",),
    )


class Wild:
    """Asks for things at random, most of them impossible."""

    def __init__(self) -> None:
        self.rng = random.Random(9)

    def decide(self, view: View) -> Action:
        return Action(self.rng.randrange(-9000, 9000), self.rng.randrange(-9000, 9000))


class Recorder:
    """Keeps a full copy of everything a controller was shown, and of what it decided."""

    def __init__(self, inner: Controller) -> None:
        self.inner = inner
        self.seen: list[str] = []

    def decide(self, view: View) -> Action:
        shown = [repr(getattr(view, f.name)) for f in fields(view) if f.name != "past"]
        action = self.inner.decide(view)
        self.seen.append(f"{shown} {view.past[-1:]!r} {len(view.past)} {action}")
        return action


def with_another_future(home: HomeYear, cut: int, seed: int) -> HomeYear:
    """The same home up to and including the step at cut, and a different one after it."""
    other = random_home(seed, cuts=0.3)
    keep = [car for car in home.cars if car.arrive <= cut]
    end = max(cut + 1, keep[-1].leave if keep else 0)
    return replace(
        home,
        load=home.load[: cut + 1] + other.load[cut + 1 :],
        sun=home.sun[: cut + 1] + other.sun[cut + 1 :],
        grid=home.grid[: cut + 1] + other.grid[cut + 1 :],
        cars=(*keep, *(car for car in other.cars if car.arrive >= end)),
    )


ALL_RULES = [o for rule in RULES for o in choices(rule)] + [
    Rule("waits", battery=True, car_from=120, give=EVENINGS[3], fill=FILLS[0], export=True)
]


class Cheat:
    """Knows the whole year, and charges if the home will use a lot some steps from now."""

    def __init__(self, home: HomeYear, ahead: int) -> None:
        self.load = home.load
        self.ahead = ahead

    def decide(self, view: View) -> Action:
        soon = self.load[len(view.past) + self.ahead :][:1]
        return Action(view.charge_most_wh if soon and soon[0] > 1500 else 0, 0)


def check_no_look_ahead(make: Callable[[HomeYear], Controller]) -> None:
    home = random_home(1)
    for cut in (0, 1, 7, 100, 101, 250, 333, 480, len(home.load) - 2):
        records = []
        for version in (home, with_another_future(home, cut, 2), with_another_future(home, cut, 3)):
            recorder = Recorder(make(version))
            simulate(version, BATTERY, 3000, recorder)
            records.append(recorder.seen)
        assert records[0][: cut + 1] == records[1][: cut + 1] == records[2][: cut + 1]
        assert records[1][cut + 1 :] != records[2][cut + 1 :]


@pytest.mark.parametrize("rule", ALL_RULES, ids=lambda rule: rule.name)
def test_the_future_never_changes_a_present_decision(rule: Rule) -> None:
    check_no_look_ahead(lambda home: rule)


def test_the_future_never_changes_what_is_shown() -> None:
    check_no_look_ahead(lambda home: Wild())


@pytest.mark.parametrize("ahead", [1, 24])
def test_a_controller_that_looks_ahead_is_caught(ahead: int) -> None:
    with pytest.raises(AssertionError):
        check_no_look_ahead(lambda home: Cheat(home, ahead))
    check_no_look_ahead(lambda home: Cheat(home, 0))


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
    for controller in (Wild(), *ALL_RULES[::5], ALL_RULES[-1]):
        run = simulate(home, battery, 3000, controller)
        check_energy(run, battery)
        need = sum(car.need_wh for car in home.cars)
        assert sum(step.car_wh for step in run.steps) + run.missed_car_wh == need


def test_rules_never_ask_for_the_impossible_and_wild_requests_are_counted() -> None:
    home = random_home(5, cuts=0)
    assert all(simulate(home, BATTERY, 3000, rule).corrections == 0 for rule in ALL_RULES)
    assert simulate(home, BATTERY, 3000, Wild()).corrections > 500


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
