"""What is left at the end of a plan may never make a worse plan look cheaper."""

import random
from dataclasses import replace
from datetime import datetime, timedelta

import pytest

from batteryornot.bill import Bank, Home
from batteryornot.home import Battery, HomeYear
from batteryornot.outlook import Follow, Outlook, Priced, Schedule, Setting, Worth
from batteryornot.rules import DO_NOTHING
from batteryornot.sim import Action, View, score, simulate
from batteryornot.steps import Ahead, CarStay
from batteryornot.tariff import SCALE, Tariff, load

BATTERY = Battery(5000, 2500)
SCHEMES = [
    ("maharashtra-lt1b", "maharashtra-2019-net-metering"),
    ("bihar-ds2", "bihar-2018-any-hour"),
]


def dearest_price(tariff: Tariff) -> float:
    """The most that one more unit can cost in rupees, duty included, if it changes no slab."""
    prices, change = tariff.units, tariff.time_of_day
    rate = max(slab.rate for slab in (*prices.each_slab, *prices.whole_period))
    if change and change.kind == "per_unit":
        rate += max(0, *change.per_unit.values())
    elif change:
        rate = rate * max(100, *change.percent.values()) // 100
    rate += sum(item.rate for item in tariff.per_unit)
    return rate * (100 + (tariff.duty.percent if tariff.duty else 0)) / 100 / SCALE


def home_from(start: datetime, days: tuple[int, int], sun: tuple[int, int]) -> HomeYear:
    """Two months, with a sun of its own for each."""
    rng = random.Random(start.month)
    steps = [(month, hour) for month in (0, 1) for hour in range(days[month] * 24)]
    return HomeYear(
        "made up",
        start,
        60,
        tuple(rng.randrange(100, 900) for _ in steps),
        tuple(rng.randrange(sun[m], sun[m] + 200) if 8 <= h % 24 < 16 else 0 for m, h in steps),
        (),
        (True,) * len(steps),
        ("everything",),
    )


def outlook(setting: Setting, home: HomeYear, steps: int, stored: int = 0) -> Outlook:
    """The first steps of a home, as a plan would see them."""
    solar = [wh * setting.home.solar_w // 1000 for wh in home.sun]
    ahead = [
        Ahead(home.start + timedelta(hours=i), 60, home.load[i] / 1000, solar[i] / 1000)
        for i in range(steps)
    ]
    view = View(
        home.start, 60, home.load[0], solar[0], True, stored, 0, 0, 5000, 950, None, 0, 0, ()
    )
    return Outlook(setting, view, ahead, [], [], Bank(), Worth(0.0, 3.0))


def made(tariff_id: str, scheme: str | None, wear: float = 0.5) -> Setting:
    home = Home("three_phase", 5000, 3000 if scheme else 0, scheme, on_time_of_day=True)
    return Setting(home, load(tariff_id), BATTERY, wear)


def at_random(home: HomeYear, steps: int, seed: int) -> Schedule:
    rng = random.Random(seed)
    most = rng.choice((100, 600, 2500))
    return {
        home.start + timedelta(hours=i): Action(rng.randrange(-most, most + 1))
        for i in range(steps)
    }


def test_energy_left_in_the_battery_never_makes_a_plan_look_cheaper() -> None:
    home = home_from(datetime(2026, 6, 1), (30, 31), (0, 0))
    ahead = outlook(made("kerala-lt1", None), home, 720)
    nothing = ahead.follow({})
    last = home.start + timedelta(hours=715)
    fills = ahead.follow({last: Action(2500), last + timedelta(hours=1): Action(2500)})
    assert fills.run.stored[-1] > 4700
    assert nothing.run.stored[-1] == 0
    assert fills.rupees > nothing.rupees
    assert nothing.no_dearer(fills)
    assert not fills.no_dearer(nothing)


def test_a_battery_that_ends_empty_looks_cheaper_only_by_what_it_saved() -> None:
    home = home_from(datetime(2026, 6, 1), (30, 31), (0, 0))
    ahead = outlook(made("kerala-lt1", None), home, 720, stored=5000)
    stays_full = ahead.follow({})
    evening = home.start + timedelta(hours=19)
    given = home.load[19]
    empties = ahead.follow({evening: Action(-given)})
    assert stays_full.run.stored[-1] == 5000
    assert empties.no_dearer(stays_full)
    saved = stays_full.rupees - empties.rupees
    dearest = dearest_price(ahead.setting.tariff)
    assert 0 < saved <= given / 1000 * dearest + 0.02


@pytest.mark.parametrize(
    ("start", "days"), [(datetime(2026, 6, 1), (30, 31)), (datetime(2027, 2, 1), (28, 31))]
)
@pytest.mark.parametrize(("tariff_id", "scheme"), SCHEMES)
def test_what_is_left_over_is_billed_as_it_was_counted_or_better(
    tariff_id: str, scheme: str, start: datetime, days: tuple[int, int]
) -> None:
    """Units are left at the end of the first month. The next one uses them, or loses them at the
    end of March. A plan that leaves no fewer units stays no dearer. One that used some up can
    turn out dearer, by what they would have been worth above the stated Rs 3 and no more.
    """
    setting = made(tariff_id, scheme)
    home = home_from(start, days, (700, 0) if start.month == 6 else (900, 500))
    steps = days[0] * 24
    ahead = outlook(setting, home, steps)
    plans: list[tuple[Priced, int]] = []
    for seed in range(24):
        first = ahead.follow(at_random(home, steps, seed))
        run = simulate(home, BATTERY, 3000, Follow(first.schedule, may_sell=True))
        rate = round(setting.wear * SCALE)
        plans.append((first, score(run, setting.home, setting.tariff, rate).total))
    assert all(first.units > 50 for first, _ in plans)
    ranked = [(a, b) for a in plans for b in plans if a is not b and a[0].no_dearer(b[0])]
    assert len(ranked) > 20
    dearest = dearest_price(setting.tariff)
    for (a, one), (b, other) in ranked:
        risk = max(b.units - a.units, 0.0) * (dearest - a.worth)
        # Each line of a bill is rounded to a paisa.
        assert one <= other + risk * 100 + 5


def test_units_that_are_left_over_never_make_a_plan_look_cheaper() -> None:
    home = home_from(datetime(2026, 6, 1), (30, 31), (0, 0))
    run = outlook(made("kerala-lt1", None), home, 720).follow({}).run
    saves = Priced(spent=100.0, units=0.0, worth=3.0, run=run)
    leaves = Priced(spent=101.0, units=50.0, worth=3.0, run=run)
    assert leaves.rupees < saves.rupees
    # It costs a rupee more, and 50 units may turn out to be worth nothing.
    assert not leaves.no_dearer(saves)
    # The other way round, using up 50 units saves only a rupee.
    assert not saves.no_dearer(leaves)
    assert replace(saves, units=49.9).no_dearer(leaves)


def test_missed_car_energy_is_counted_at_its_price() -> None:
    """A cut over the whole stay leaves the car short whatever is asked. The price counts it."""
    start = datetime(2026, 6, 1)
    ahead = [Ahead(start + timedelta(hours=i), 60, 0.2, 0.0, grid=(i >= 4)) for i in range(12)]
    view = View(start, 60, 200, 0, False, 0, 0, 0, 5000, 950, None, 0, 0, ())
    here = made("bihar-ds2", None, wear=4.0)

    def spent(need: float) -> float:
        stays = [CarStay(0, 4, need)] if need else []
        priced = Outlook(here, view, ahead, stays, [], Bank(), Worth(0.0, 0.0)).price(DO_NOTHING)
        assert priced.run.missed_car_wh == round(need * 1000)
        return priced.spent

    # The only difference the car makes is the energy it misses, at Rs 25 a kWh.
    assert spent(9.0) - spent(0.0) == pytest.approx(9.0 * 25, abs=0.01)
