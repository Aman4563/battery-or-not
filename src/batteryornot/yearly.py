"""What a year costs one home, without a battery and with one, under every reading of its rules.

`answer.py` takes these costs and says whether a battery pays. The price of the battery is not in
them, and neither is its wear.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import timedelta

from batteryornot.answer import Option, Results
from batteryornot.bill import Home, scheme_of, ways, year
from batteryornot.home import NO_BATTERY, Battery, HomeYear
from batteryornot.meter import Readings
from batteryornot.rules import (
    CAR_LATER,
    CAR_TIMES,
    DO_NOTHING,
    DRAWS,
    EXPORT_AT_PEAK,
    FILL_AND_EXPORT,
    FILL_WHEN_CHEAP,
    SAVE_FOR_PEAK,
    STORE_SUN,
    UNITS,
    WATCH_UNITS,
    Rule,
    Window,
)
from batteryornot.sim import missed_car_cost, simulate
from batteryornot.tariff import Tariff

AT_ONCE, TEN, ELEVEN, MIDNIGHT, _ = CAR_TIMES


@dataclass(frozen=True)
class Hours:
    """The hours that matter under one set of prices or solar rules."""

    car_from: int | None
    """When the car may start, after the dear evening."""
    evening: Window
    cheap: Window


KERALA = Hours(TEN, (18 * 60, 22 * 60), (6 * 60, 18 * 60))
"""Kerala's prices by time of day."""
KERALA_SOLAR = Hours(MIDNIGHT, (18 * 60, 24 * 60), (6 * 60, 18 * 60))
"""Kerala's 2025 solar rules, where the evening ends at 23:30."""
BIHAR = Hours(ELEVEN, (17 * 60, 23 * 60), (9 * 60, 17 * 60))
MAHARASHTRA = Hours(AT_ONCE, (17 * 60, 6 * 60), (9 * 60, 17 * 60))
"""The evening and the night cost the same there, so nothing is gained by waiting for the night."""


def _at(rule: Rule, hours: Hours) -> Rule:
    fill = hours.cheap if rule.fill else None
    return replace(rule, car_from=hours.car_from, give=hours.evening, fill=fill)


RUNS: tuple[Rule, ...] = (
    # Without a battery: every way to move the car's charge that a run below has as well.
    DO_NOTHING,
    *(replace(CAR_LATER, car_from=at) for at in CAR_TIMES[1:]),
    replace(CAR_LATER, car_from=None, spread_car=True),
    *(replace(_at(CAR_LATER, BIHAR), draw_most_w=most) for most in DRAWS[1:]),
    # With one: spare sun, whatever the hour, with the car at each of its times.
    *(replace(STORE_SUN, car_from=at) for at in CAR_TIMES[:4]),
    replace(STORE_SUN, spread_car=True),
    # The hours of each tariff, with and without a fill from the grid and a sale in the evening.
    *(
        _at(rule, hours)
        for hours in (KERALA, KERALA_SOLAR, BIHAR, MAHARASHTRA)
        for rule in (SAVE_FOR_PEAK, EXPORT_AT_PEAK, FILL_WHEN_CHEAP, FILL_AND_EXPORT)
    ),
    # Bihar's charge on the highest draw of the month.
    *(
        replace(_at(rule, BIHAR), draw_most_w=most)
        for rule in (SAVE_FOR_PEAK, FILL_WHEN_CHEAP)
        for most in DRAWS[1:]
    ),
    # A fill that leaves room for the sun.
    *(replace(_at(FILL_WHEN_CHEAP, KERALA_SOLAR), fill_to_percent=level) for level in (50, 25)),
    # Kerala's limit of 250 units a month, above which its prices by time of day begin.
    replace(_at(FILL_WHEN_CHEAP, KERALA), units=UNITS[0]),
    *(replace(_at(WATCH_UNITS, hours), net_units=True) for hours in (KERALA, KERALA_SOLAR)),
)
"""Every run of an answer, at most 40 of them with a battery. They were chosen by the hours and
limits in the tariff files, before any result was seen. `docs/answer.md` lists them in words.
"""


def name_of(rule: Rule) -> str:
    return rule.name if rule == DO_NOTHING else f"{rule.name}: {rule.settings}"


@dataclass(frozen=True)
class _Kept:
    """The part of a run that a bill needs. A whole run of a year takes megabytes."""

    rule: Rule
    months: tuple[Readings, ...]
    missed_paise: int
    discharged_wh: int


def yearly(
    home: Home,
    battery: Battery,
    tariff: Tariff,
    home_year: HomeYear,
    runs: Sequence[Rule] = RUNS,
) -> tuple[Results, ...]:
    """What every run costs from 1 April to 31 March, under each reading that `ways` gives."""
    _check_year(home_year)
    if battery.capacity_wh <= 0 or battery.power_w <= 0:
        raise ValueError("A battery needs a size and a power above zero.")
    readings = ways(home, tariff, home_year.start.date())
    kept = []
    for rule in runs:
        if rule.export and home.scheme is None:
            # Without a solar scheme nothing may be sent to the grid.
            continue
        run = simulate(home_year, battery if rule.battery else NO_BATTERY, home.solar_w, rule)
        missed = missed_car_cost(run.missed_car_wh)
        kept.append(_Kept(rule, tuple(run.months(tariff)), missed, run.discharged_wh))

    found = []
    for way, choices in readings:
        without, with_battery = {}, []
        for one in kept:
            bills = year(one.months, way, tariff, choices)
            option = Option(
                bills.total + one.missed_paise,
                sum(bill.billed_wh for bill in bills.bills),
                one.discharged_wh,
            )
            if one.rule.battery:
                with_battery.append(option)
            else:
                without[name_of(one.rule)] = option
        scheme = scheme_of(way, tariff)
        found.append(
            Results(
                reading=f"{scheme.id}: {choices}" if scheme else "no solar",
                without=without,
                battery=tuple(with_battery),
                # The same gaps in every month: they go by the home and the scheme.
                missing=bills.bills[0].missing,
                scheme=way.scheme,
                disputed=scheme is not None and scheme.status.state == "disputed",
                rules=scheme.plain if scheme else None,
                left_out=scheme.left_out if scheme else None,
            )
        )
    return tuple(found)


def _check_year(home_year: HomeYear) -> None:
    start = home_year.start
    end = start + timedelta(minutes=home_year.minutes * len(home_year.load))
    first = (start.month, start.day, start.hour, start.minute) == (4, 1, 0, 0)
    if not first or end != start.replace(year=start.year + 1):
        raise ValueError(
            "The home's year has to run from 1 April to 31 March, when solar units are settled."
        )
