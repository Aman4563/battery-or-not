"""Months that end close to a limit of the bill. A plan may never cost more than doing nothing."""

import random
from dataclasses import dataclass
from datetime import datetime
from itertools import pairwise

import pytest

from batteryornot.bill import Home, ceil
from batteryornot.home import Battery, HomeYear
from batteryornot.outlook import Setting
from batteryornot.planner import MONTH_PLAN, Known, Planner
from batteryornot.rules import DO_NOTHING
from batteryornot.sim import Controller, View, score, simulate
from batteryornot.tariff import SCALE, FixedByDemand, FixedByUnits, Tariff, load

HOURS = 30 * 24
CASES = 540
GROUPS = 18
SCHEMES = {
    "kerala-lt1": (None, "kerala-2025-net-metering", "kerala-2025-net-billing"),
    "bihar-ds2": (None, "bihar-2018-same-zone", "bihar-2018-any-hour"),
    "maharashtra-lt1b": (None, "maharashtra-2019-net-metering"),
}


def limits(tariff: Tariff) -> list[tuple[str, int]]:
    """Every number of units, and every demand in W, at which a price or a charge changes."""
    units = {slab.up_to for slab in (*tariff.units.each_slab, *tariff.units.whole_period)}
    demand: set[int] = set()
    if isinstance(tariff.fixed, FixedByUnits):
        units |= {row.up_to for row in tariff.fixed.rows}
    if isinstance(tariff.fixed, FixedByDemand):
        lowest = ceil(5000 * tariff.fixed.least_percent_of_contract, 100_000)
        demand = {kw * 1000 for kw in range(lowest, 8)}
        demand.add(50 * tariff.fixed.excess_above_percent_of_contract)
    found = [("units", limit * 1000) for limit in sorted(limit for limit in units if limit)]
    return found + [("demand", limit) for limit in sorted(demand)]


@dataclass(frozen=True)
class Case:
    name: str
    setting: Setting
    home: HomeYear
    first: int
    """The first step that the planner decides."""


def month_end(seed: int, *, last_hours: tuple[int, int] = (3, 6)) -> Case:
    """The month ends within 0.1 units or 0.1 kW of a limit if the battery does nothing."""
    rng = random.Random(seed)
    tariff_id = list(SCHEMES)[seed % 3]
    tariff = load(tariff_id)
    known = limits(tariff)
    kind, limit = known[(seed // 6) % len(known)]
    # Even seeds stay below the limit, or on it, and odd ones go over it.
    off = rng.randrange(1, 101) if seed // 3 % 2 else -rng.randrange(101)
    scheme = SCHEMES[tariff_id][seed // (6 * len(known)) % len(SCHEMES[tariff_id])]
    first = HOURS - rng.randint(*last_hours)
    ahead = [rng.randrange(100, 1500) for _ in range(first, HOURS)]
    if kind == "demand":
        ahead[rng.randrange(len(ahead))] = limit + off
        early = rng.randrange(50_000, 200_000)
    else:
        early = limit + off - sum(ahead)
    before = [early * i // first for i in range(first + 1)]
    home = HomeYear(
        "made up",
        datetime(2026, 6, 1),
        60,
        (*(b - a for a, b in pairwise(before)), *ahead),
        (0,) * HOURS,
        (),
        (True,) * HOURS,
        ("everything",),
    )
    solar = 3000 if scheme else 0
    here = Setting(
        Home("three_phase", 5000, solar, scheme, on_time_of_day=True),
        tariff,
        Battery(5000, 2500),
        rng.choice((0.5, 1.0, 4.0)),
    )
    return Case(f"{seed}: {tariff_id} {scheme} {kind} {limit} {off:+}", here, home, first)


@dataclass
class From:
    first: int
    controller: Controller

    def decide(self, view: View):  # type: ignore[no-untyped-def]
        early = len(view.past) < self.first
        return (DO_NOTHING if early else self.controller).decide(view)


def costs(case: Case) -> tuple[int, int, Planner]:
    """What the planner and doing nothing cost, in paise."""
    here = case.setting
    planner = Planner(here, Known(case.home, here.home.solar_w))
    planned, nothing = (
        score(
            simulate(case.home, here.battery, here.home.solar_w, From(case.first, controller)),
            here.home,
            here.tariff,
            round(here.wear * SCALE),
            here.choices,
        ).total
        for controller in (planner, DO_NOTHING)
    )
    return planned, nothing, planner


def test_every_limit_is_tried_on_both_sides() -> None:
    """The limits of the three tariffs, each below and above, with every solar scheme."""
    names = [month_end(seed).name.split(": ")[1].rsplit(" ", 1) for seed in range(CASES)]
    tried = {(name, off.startswith("+") and off != "+0") for name, off in names}
    for tariff_id, schemes in SCHEMES.items():
        for kind, limit in limits(load(tariff_id)):
            for scheme in schemes:
                for over in (False, True):
                    assert (f"{tariff_id} {scheme} {kind} {limit}", over) in tried


@pytest.mark.parametrize(
    "group", [0, *(pytest.param(n, marks=pytest.mark.slow) for n in range(1, GROUPS))]
)
def test_the_planner_is_never_dearer_than_doing_nothing(group: int) -> None:
    for seed in range(group, CASES, GROUPS):
        case = month_end(seed)
        planned, nothing, planner = costs(case)
        assert planned <= nothing, case.name
        assert planner.failures == 0, case.name
        assert planner.period, case.name
        assert planner.period.claim is MONTH_PLAN, case.name
