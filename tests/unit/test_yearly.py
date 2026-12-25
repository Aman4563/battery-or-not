"""The yearly cost of one home, without a battery and with one.

Three homes are worked out by hand. Each lives the same three days over and over. The rates are
typed here again from the published orders, and every line of a bill is rounded as those bills are.
"""

import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from functools import cache
from pathlib import Path

import pytest

from batteryornot.answer import Option, Results, answer
from batteryornot.bill import Home, ways
from batteryornot.home import Battery, HomeYear, Session
from batteryornot.offers import FILE, read_offers
from batteryornot.rules import (
    CAR_TIMES,
    DO_NOTHING,
    DRAWS,
    EVENINGS,
    EXPORT_AT_PEAK,
    FILL_LEVELS,
    FILL_WHEN_CHEAP,
    FILLS,
    RULES,
    STORE_SUN,
    UNITS,
    Rule,
)
from batteryornot.sim import Action, View
from batteryornot.tariff import NetMetering, load, tariff_ids
from batteryornot.yearly import RUNS, name_of, yearly

APRIL = datetime(2026, 4, 1)
RANGE = read_offers(FILE.read_text("utf-8")).range()

BATTERY = Battery(4000, 2000, into=1000, out_of=800)
"""It takes 4 kWh in and gives 3.2 kWh back, so that every amount below is a whole one."""

MONTHS = (
    (10, 10, 10),
    (11, 10, 10),
    (10, 10, 10),
    (10, 11, 10),
    (10, 10, 11),
    (10, 10, 10),
    (11, 10, 10),
    (10, 10, 10),
    (10, 11, 10),
    (10, 10, 11),
    (10, 9, 9),
    (10, 11, 10),
)
"""How often each month from April to March has the first, the second and the third day."""


def test_the_days_are_counted_right() -> None:
    first = 0
    for days, counted in zip((30, 31, 30, 31, 31, 30, 31, 30, 31, 31, 28, 31), MONTHS, strict=True):
        found = Counter(day % 3 for day in range(first, first + days))
        assert tuple(found[k] for k in range(3)) == counted
        first += days
    assert first == 365


def repeated(
    load: Sequence[Sequence[int]],
    sun: Sequence[Sequence[int]] | None = None,
    cars: Sequence[tuple[int, int, int] | None] = (None, None, None),
) -> HomeYear:
    """The year of a home that lives three days over and over. A car stays from one hour to another
    of its day and needs some Wh.
    """
    days = range(365)
    stays = [(day, cars[day % 3]) for day in days]
    return HomeYear(
        id="three days",
        start=APRIL,
        minutes=60,
        load=tuple(load[day % 3][hour] for day in days for hour in range(24)),
        sun=tuple(sun[day % 3][hour] if sun else 0 for day in days for hour in range(24)),
        cars=tuple(
            Session(day * 24 + stay[0], day * 24 + stay[1], stay[2]) for day, stay in stays if stay
        ),
        grid=(True,) * (365 * 24),
        simulated=("everything",),
    )


def hours(*blocks: tuple[int, int, int], other: int = 0) -> list[int]:
    """Wh for each hour of a day: blocks from one hour to another, and the rest."""
    day = [other] * 24
    for start, end, amount in blocks:
        day[start:end] = [amount] * (end - start)
    return day


def paise(kwh: str | Decimal, rupees: str) -> int:
    """One line of a bill."""
    exact = Decimal(kwh) * Decimal(rupees) * 100
    return int(exact.quantize(Decimal(1), ROUND_HALF_UP))


def kwh(counts: tuple[int, int, int], *each: str) -> Decimal:
    """Units in a month, from those of each of the three days."""
    return sum((n * Decimal(one) for n, one in zip(counts, each, strict=True)), Decimal(0))


def test_a_home_without_solar_by_hand() -> None:
    """Bihar: Rs 7.42 a unit, at 80% from 9:00 to 17:00 and at 110% from 17:00 to 23:00.

    Every day uses 0.2 kWh an hour, and 1 kWh an hour from 17:00 to 23:00. That is 1.6 kWh when it
    is cheap, 6 when it is dear and 2 in between. On the first day a car is home from 17:00 to
    midnight and needs 3.3 kWh, one hour of charging. On the third it stops at 20:00 for one hour,
    needs 4 kWh and gets 3.3. So it misses 0.7.
    """
    day = hours((17, 23, 1000), other=200)
    made = repeated([day] * 3, cars=((17, 24, 3300), None, (20, 21, 4000)))
    home = Home("single_phase", 4000, on_time_of_day=True)
    later = next(r for r in RUNS if r.car_from == 23 * 60 and not (r.battery or r.draw_most_w))
    battery = replace(FILL_WHEN_CHEAP, car_from=23 * 60, give=(17 * 60, 23 * 60))
    found = yearly(home, BATTERY, load("bihar-ds2"), made, (DO_NOTHING, later, battery))

    missed = 121 * Decimal("0.7") * 25 * 100
    nothing = moved = with_battery = int(missed)
    for month in MONTHS:
        cheap = kwh(month, "1.6", "1.6", "1.6")
        # 1 kW of use and 3.3 kW of car are more than 105% of the 4 kW in the contract. So the home
        # pays Rs 80 for each of the 4, and twice that for the one begun above them.
        above = 4 * 8000 + 16_000
        nothing += paise(cheap, "5.936") + paise(kwh(month, "9.3", "6", "9.3"), "8.162")
        nothing += paise(kwh(month, "2", "2", "2"), "7.42") + above
        moved += paise(cheap, "5.936") + paise(kwh(month, "6", "6", "9.3"), "8.162")
        moved += paise(kwh(month, "5.3", "2", "2"), "7.42") + above
        # It fills with 4 kWh from 9:00 and gives 1, 1, 1 and 0.2 from 17:00. While the car stops,
        # the home draws 4.1 kW, which is within 105%: five begun kW.
        with_battery += paise(kwh(month, "5.6", "5.6", "5.6"), "5.936")
        with_battery += paise(kwh(month, "2.8", "2.8", "6.1"), "8.162")
        with_battery += paise(kwh(month, "5.3", "2", "2"), "7.42") + 5 * 8000

    units = 365 * 9600 + 122 * 3300 + 121 * 3300
    assert found == (
        Results(
            reading="no solar",
            without={
                "do nothing": Option(nothing, units),
                "charge the car later: car waits from 17:00 to 23:00": Option(moved, units),
            },
            battery=(Option(with_battery, units + 365 * 800, 365 * 3200),),
            missing=load("bihar-ds2").missing,
            scheme=None,
            disputed=False,
            rules=None,
            left_out=None,
        ),
    )


SUNNY = [[0] * 8 + [sun] * 8 + [0] * 8 for sun in (800, 0, 400)]
"""Wh from each kW of solar, from 8:00 to 16:00: a clear day, a dark one and a hazy one."""
QUIET = hours((8, 16, 500), (18, 24, 500), other=100)
"""8 kWh a day: 4 while the sun may shine, 1 in between and 3 from 18:00 on."""


def kerala_energy(units: Decimal) -> int:
    """Kerala's slabs for up to 200 units a month, and the duty of 10% on them."""
    assert 100 < units <= 200
    third, fourth = min(units - 100, Decimal(50)), max(units - 150, Decimal(0))
    slabs = paise("50", "3.35") + paise("50", "4.25") + paise(third, "5.35")
    slabs += paise(fourth, "7.20")
    return slabs + int((Decimal(slabs) / 10).quantize(Decimal(1), ROUND_HALF_UP))


def test_a_home_on_net_billing_by_hand() -> None:
    """Kerala, with 5 kW of solar. It buys at the slabs, sells at Rs 3.07, and at 150% of that from
    18:00 to 23:30.

    The clear day makes 32 kWh and uses 4 of them. The hazy day makes 16 and uses 4. Money that the
    exports leave over is moved from bill to bill, and paid on 31 March. So the year costs all that
    is charged less all that is earned.
    """
    made = repeated([QUIET] * 3, SUNNY)
    home = Home("single_phase", 5000, 5000, "kerala-2025-net-billing")
    battery = replace(EXPORT_AT_PEAK, give=(18 * 60, 24 * 60))
    found = yearly(home, BATTERY, load("kerala-lt1"), made, (DO_NOTHING, battery))

    # Three meter rents: Rs 6, 10 and 30.
    nothing = with_battery = 12 * 4600
    for month in MONTHS:
        # The fixed charge goes by all the units used: up to 250 it is Rs 160 a month.
        assert 200 < kwh(month, "8", "8", "8") <= 250
        nothing += kerala_energy(kwh(month, "4", "8", "4")) + 16_000
        nothing -= paise(kwh(month, "28", "0", "12"), "3.07")
        # On the clear and the hazy day the battery stores 4 kWh and gives 2 from 18:00 and 1.2 from
        # 19:00. The home uses 1 of these 3.2 and sells 2.2. The 0.8 lost in the battery count as
        # used, which lifts all months but February over 250 units, where the charge is Rs 220.
        used = kwh(month, "8.8", "8", "8.8")
        assert (used <= 250) == (month == (10, 9, 9))
        with_battery += kerala_energy(kwh(month, "3", "8", "3"))
        with_battery += 22_000 if used > 250 else 16_000
        with_battery -= paise(kwh(month, "24", "0", "8"), "3.07")
        with_battery -= paise(kwh(month, "2.2", "0", "2.2"), "4.605")

    scheme = next(s for s in load("kerala-lt1").solar if s.id == home.scheme)
    fuel = next(gap for gap in load("kerala-lt1").missing if gap.highest)
    assert found == (
        Results(
            reading=found[0].reading,
            without={"do nothing": Option(nothing, 122 * 4000 + 122 * 8000 + 121 * 4000)},
            battery=(Option(with_battery, 243 * 3000 + 122 * 8000, 243 * 3200),),
            missing=(fuel,),
            scheme="kerala-2025-net-billing",
            disputed=True,
            rules="Kerala's 2025 rules",
            left_out=scheme.left_out,
        ),
    )


def test_a_home_on_net_metering_by_hand() -> None:
    """Maharashtra, with the same days. The sun makes more than the home uses, so a month costs only
    Rs 130 and 16% duty, and all that is left over is paid on 31 March at Rs 2.82 a unit.
    """
    made = repeated([QUIET] * 3, SUNNY)
    home = Home("single_phase", 5000, 5000, "maharashtra-2019-net-metering", on_time_of_day=True)
    found = yearly(home, BATTERY, load("maharashtra-lt1b"), made, (DO_NOTHING, STORE_SUN))
    over = 122 * 32 + 121 * 16 - 365 * 8
    lost = 243 * Decimal("0.8")
    for reading in found:
        assert reading.without == {
            "do nothing": Option(12 * 15_080 - paise(str(over), "2.82"), 0),
        }
        # The battery empties itself on each evening after sun, and 0.8 kWh are lost each time.
        given = Option(12 * 15_080 - paise(over - lost, "2.82"), 0, 243 * 3200)
        assert reading.battery == (given,)
    assert [r.reading.split("; ")[0] for r in found] == [
        "maharashtra-2019-net-metering: solar units cancel dear hours first",
        "maharashtra-2019-net-metering: solar units cancel cheap hours first",
    ]


# The list of runs.


def car_settings(rule: Rule) -> tuple[int | None, bool, int | None]:
    return rule.car_from, rule.spread_car, rule.draw_most_w


def test_the_list_is_short_and_its_settings_are_the_known_ones() -> None:
    assert len(set(RUNS)) == len(RUNS)
    assert len({name_of(rule) for rule in RUNS}) == len(RUNS)
    assert sum(rule.battery for rule in RUNS) <= 40
    known = {rule.name for rule in RULES}
    assert {rule.name for rule in RUNS} == known
    for rule in RUNS:
        assert rule.car_from in CAR_TIMES
        assert rule.draw_most_w in DRAWS
        assert rule.fill_to_percent in FILL_LEVELS
        assert rule.fill is None or rule.fill in FILLS
        assert rule.units is None or rule.units in UNITS
        base = next(one for one in RULES if one.name == rule.name)
        assert rule.give == base.give == (0, 1440) or rule.give in EVENINGS
        assert (rule.battery, rule.export) == (base.battery, base.export)


def test_a_battery_gets_no_credit_for_what_moving_the_car_does_alone() -> None:
    """Each way to charge the car that goes with a battery is there without one too."""
    alone = {car_settings(rule) for rule in RUNS if not rule.battery}
    assert {car_settings(rule) for rule in RUNS if rule.battery} <= alone
    assert car_settings(DO_NOTHING) in alone


def test_the_hours_of_every_tariff_are_in_the_list() -> None:
    """For each tariff's dear evening and cheap day there is a battery that serves the one and is
    filled in the other.
    """
    for tariff_id in tariff_ids():
        tariff = load(tariff_id)
        change = tariff.time_of_day
        assert change
        prices = change.percent if change.kind == "percent" else change.per_unit
        dear, cheap = max(prices.values()), min(prices.values())
        spans = {
            zone.id: {(p.start, p.end) for p in zone.periods}
            for zone in tariff.zones
            if prices[zone.id] in (dear, cheap)
        }
        evening = min(
            start
            for zone, periods in spans.items()
            for start, _ in periods
            if prices[zone] == dear and start >= 12 * 60
        )
        day = next(p for zone, p in spans.items() if prices[zone] == cheap)
        assert any(rule.fill in day and rule.give[0] == evening for rule in RUNS), tariff_id


def clock(minute: int) -> str:
    return "midnight" if minute % 1440 == 0 else f"{minute // 60}:{minute % 60:02}"


def test_the_document_names_the_same_runs() -> None:
    text = (Path(__file__).parents[2] / "docs/answer.md").read_text("utf-8")
    counts = Counter(rule.name for rule in RUNS if rule.battery)
    for name, count in counts.items():
        assert re.search(rf"^\| {name} \|.* \| {count} \|$", text, re.IGNORECASE | re.MULTILINE), (
            name
        )
    alone = len(RUNS) - counts.total()
    assert f"**Without a battery,** {alone} runs:" in text
    assert f"**With a battery,** {counts.total()} runs of" in text
    # Every set of hours has a row, and there is no other row.
    rows = {
        f"{clock(rule.give[0])} to {clock(rule.give[1])} | "
        f"{clock(rule.fill[0])} to {clock(rule.fill[1])} | "
        f"{'It does not wait' if rule.car_from is None else clock(rule.car_from)} |"
        for rule in RUNS
        if rule.battery and rule.fill
    }
    found = re.findall(
        r"^\| [^|]+ \| (\d+:\d+ to [^|]+ \| \d+:\d+ to [^|]+ \| [^|]+ \|)$", text, re.M
    )
    assert sorted(found) == sorted(rows)


# Real rules of every tariff on made-up homes.


@dataclass(frozen=True)
class Idle(Rule):
    """A battery that is there and never used."""

    def decide(self, view: View) -> Action:
        return Rule.decide(replace(self, battery=False), view)


def made_up(seed: int, minutes: int = 60) -> HomeYear:
    """A year without a pattern. Every value is made up."""
    count = 365 * 24 * 60 // minutes
    # A fixed row of numbers that looks random, without a generator.
    row = [(seed * 7919 + k * k * 31 + k * 104_729) % 997 for k in range(count)]
    per_hour = 60 // minutes
    sun = tuple(
        value * 700 // 997 // per_hour if 7 <= k // per_hour % 24 < 17 else 0
        for k, value in enumerate(row)
    )
    cars = tuple(
        Session((day * 24 + 18) * per_hour, (day * 24 + 31) * per_hour, 2000 + row[day] * 9)
        for day in range(0, 363, 2)
    )
    return HomeYear(
        id=f"made up {seed}",
        start=APRIL,
        minutes=minutes,
        load=tuple((100 + value) // per_hour for value in row),
        sun=sun,
        cars=cars,
        grid=(True,) * count,
        simulated=("everything",),
    )


HOMES = [
    (tariff_id, scheme)
    for tariff_id in tariff_ids()
    for scheme in (None, *(s.id for s in load(tariff_id).solar))
]


def home_on(scheme: str | None) -> Home:
    return Home("three_phase", 5000, 3000 if scheme else 0, scheme, on_time_of_day=True)


SIZE = Battery(5120, 2500)


@cache
def whole_list(tariff_id: str, scheme: str | None) -> tuple[Results, ...]:
    return yearly(home_on(scheme), SIZE, load(tariff_id), made_up(3))


@pytest.mark.parametrize(("tariff_id", "scheme"), HOMES)
def test_an_idle_battery_costs_as_much_as_none(tariff_id: str, scheme: str | None) -> None:
    rules = [rule for rule in RUNS if not rule.battery]
    idle = [Idle(name=rule.name, battery=True, car_from=rule.car_from) for rule in rules[:3]]
    found = yearly(home_on(scheme), SIZE, load(tariff_id), made_up(1), (*rules[:3], *idle))
    for reading in found:
        assert list(reading.without.values()) == list(reading.battery)


@pytest.mark.parametrize(("tariff_id", "scheme"), HOMES)
def test_every_reading_comes_with_what_the_tariff_file_says(
    tariff_id: str, scheme: str | None
) -> None:
    tariff, home = load(tariff_id), home_on(scheme)
    readings = ways(home, tariff, APRIL.date())
    found = whole_list(tariff_id, scheme)
    assert [one.scheme for one in found] == [way.scheme for way, _ in readings]
    assert len({one.reading for one in found}) == len(readings)
    for one in found:
        own = next((s for s in tariff.solar if s.id == one.scheme), None)
        assert one.rules == (own.plain if own else None)
        assert one.left_out == (own.left_out if own else None)
        assert one.disputed == (own is not None and own.status.state == "disputed")
        assert any(gap.highest for gap in one.missing)
        unknown_end = isinstance(own, NetMetering) and own.year_end.kind == "unknown"
        assert any(gap.about == "year_end" for gap in one.missing) == unknown_end
        runs = [rule for rule in RUNS if home.scheme or not rule.export]
        assert list(one.without) == [name_of(rule) for rule in runs if not rule.battery]
        assert len(one.battery) == sum(rule.battery for rule in runs)


@pytest.mark.parametrize(("tariff_id", "scheme"), HOMES)
def test_a_free_battery_is_never_a_no(tariff_id: str, scheme: str | None) -> None:
    results = whole_list(tariff_id, scheme)
    free = replace(RANGE, price=(0, 0))
    assert answer(results, free, SIZE.capacity_wh).verdict != "no"


@pytest.mark.parametrize("tariff_id", tariff_ids())
def test_more_surcharge_never_makes_a_battery_better_without_solar(tariff_id: str) -> None:
    """The home then buys what the battery loses as well, so it has at least as many units."""
    (found,) = whole_list(tariff_id, None)
    most = max(option.billed_wh for option in found.without.values())
    assert min(option.billed_wh for option in found.without.values()) == most
    for run in found.battery:
        assert run.billed_wh >= most
        assert (run.billed_wh > most) == (run.discharged_wh > 0)


def test_a_battery_that_gives_nothing_back_shows_as_such() -> None:
    """Without sun and without a fill from the grid a battery has nothing to give."""
    (found,) = whole_list("bihar-ds2", None)
    runs = [rule for rule in RUNS if rule.battery and not rule.export]
    for rule, run in zip(runs, found.battery, strict=True):
        assert (run.discharged_wh > 0) == (rule.fill is not None)


def test_steps_of_half_an_hour_are_taken_too() -> None:
    made = made_up(5, 30)
    (found,) = yearly(home_on(None), SIZE, load("kerala-lt1"), made, RUNS[:1] + RUNS[-1:])
    assert list(found.without) == ["do nothing"]


# What is refused.


def test_only_a_whole_year_from_april_is_taken() -> None:
    whole = made_up(1)
    words = "The home's year has to run from 1 April to 31 March, when solar units are settled."
    one_day = 24
    short = replace(
        whole,
        load=whole.load[one_day:],
        sun=whole.sun[one_day:],
        grid=whole.grid[one_day:],
        cars=(),
    )
    long = replace(
        whole,
        load=whole.load + whole.load[:one_day],
        sun=whole.sun + whole.sun[:one_day],
        grid=whole.grid + whole.grid[:one_day],
    )
    for bad in (short, long, replace(whole, start=datetime(2026, 1, 1))):
        with pytest.raises(ValueError, match=f"^{words}$"):
            yearly(home_on(None), SIZE, load("bihar-ds2"), bad)


@pytest.mark.parametrize("size", [(0, 0), (0, 2500), (5000, 0)])
def test_a_battery_of_size_zero_is_refused(size: tuple[int, int]) -> None:
    with pytest.raises(ValueError, match=r"^A battery needs a size and a power above zero\.$"):
        yearly(home_on(None), Battery(*size), load("bihar-ds2"), made_up(1))


def test_a_scheme_of_another_tariff_is_refused() -> None:
    with pytest.raises(ValueError, match="bihar-ds2 has no solar scheme 'kerala-2025"):
        yearly(home_on("kerala-2025-net-billing"), SIZE, load("bihar-ds2"), made_up(1))


def test_a_year_that_the_tariff_does_not_cover_is_refused() -> None:
    before = replace(made_up(1), start=datetime(2025, 4, 1))
    with pytest.raises(ValueError, match="0 tariffs cover April 2025"):
        yearly(home_on(None), SIZE, load("bihar-ds2"), before, RUNS[:1])
