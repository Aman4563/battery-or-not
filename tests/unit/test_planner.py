"""The planner against brute force: every schedule on a grid is priced by the bill calculator."""

import random
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from itertools import pairwise, product

import pytest

from batteryornot.bill import Choices, Home, next_month, year
from batteryornot.equations import CLEAR, Carried
from batteryornot.home import Battery
from batteryornot.meter import Readings, day_bounds
from batteryornot.planner import Built, Setting, So, Worth, build
from batteryornot.sim import after, charge_most, discharge_most
from batteryornot.solver import Lin, Solution
from batteryornot.steps import Ahead, month_of
from batteryornot.tariff import load

NOTHING_LEFT = Worth(0, 0)
WEAR = 0.5


@dataclass(frozen=True)
class Tiny:
    setting: Setting
    steps: tuple[Ahead, ...]
    outside: dict[date, So]
    stored: int


def meter(case: Tiny, moved: tuple[int, ...]) -> list[Readings]:
    """What the meter would read if the battery moved these Wh, as seen by the house."""
    bounds = day_bounds(case.setting.tariff)
    months = []
    for month, so in case.outside.items():
        imported = [round(x * 1000) for x in so.imported]
        exported = [round(x * 1000) for x in so.exported]
        made, peak = round(so.generated * 1000), round(so.peak_kw * 1000)
        for step, wh in zip(case.steps, moved, strict=True):
            if month_of(step.start) != month:
                continue
            flow = round(step.load * 1000) - round(step.solar * 1000) + wh
            begin = step.start.hour * 60
            for part, (low, high) in enumerate(pairwise(bounds)):
                inside = max(min(high, begin + 60) - max(low, begin), 0)
                imported[part] += round(max(flow, 0) * inside / 60)
                exported[part] += round(max(-flow, 0) * inside / 60)
            made += round(step.solar * 1000)
            peak = max(peak, flow)
        months.append(Readings(month, bounds, tuple(imported), tuple(exported), peak, made))
    return months


def true_cost(case: Tiny, moved: tuple[int, ...]) -> float | None:
    """Bills plus wear in rupees, or None if the battery or the home can't do it."""
    battery, stored = case.setting.battery, case.stored
    for wh in moved:
        if not -discharge_most(battery, stored, 60) <= wh <= charge_most(battery, stored, 60):
            return None
        stored = after(battery, stored, wh)
    readings = meter(case, moved)
    if case.setting.home.scheme is None and any(sum(r.exported) for r in readings):
        return None
    result = year(readings, case.setting.home, case.setting.tariff, case.setting.choices)
    given = sum(-min(wh, 0) for wh in moved)
    # Credit left at the end is money that is paid later. The planner counts it too.
    return (result.total - result.bank.paise) / 100 + given * case.setting.wear / 1000


def plan(case: Tiny, clear: float) -> tuple[Built, Solution]:
    built = build(
        case.setting,
        case.steps,
        (),
        Lin(const=case.stored / 1000),
        Carried(),
        case.outside,
        NOTHING_LEFT,
        clear=clear,
    )
    found = built.problem.solve()
    assert found.complete
    assert found.bound == pytest.approx(found.cost, abs=1e-2)
    return built, found


def carry_out(case: Tiny, built: Built, found: Solution) -> tuple[int, ...]:
    """The plan in whole Wh, held to what the battery can do, as the simulator does it."""
    battery, stored, moved = case.setting.battery, case.stored, []
    for charge, discharge in zip(built.moves.charge, built.moves.discharge, strict=True):
        wh = round((found[charge] - found[discharge]) * 1000)
        wh = max(-discharge_most(battery, stored, 60), min(wh, charge_most(battery, stored, 60)))
        stored = after(battery, stored, wh)
        moved.append(wh)
    return tuple(moved)


def best_of_all(case: Tiny, levels: int) -> float:
    """The lowest true cost over a grid of schedules."""
    power = case.setting.battery.power_w
    options = [round(power * (2 * i / (levels - 1) - 1)) for i in range(levels)]
    costs = [true_cost(case, moved) for moved in product(options, repeat=len(case.steps))]
    return min(cost for cost in costs if cost is not None)


def just_below_a_limit(readings: Readings, setting: Setting) -> bool:
    """Every limit of these tariffs is a multiple of 50 units, or a whole kW of demand."""
    taken, sent = sum(readings.imported), sum(readings.exported)
    used = taken + (readings.generated or 0) - sent
    margin = round(CLEAR * 1000) + 1
    units = any(-amount % 50_000 <= margin for amount in (taken, taken - sent, used))
    return units or (setting.tariff.id == "bihar-ds2" and -readings.peak_w % 1000 <= margin)


def check(case: Tiny, levels: int) -> None:
    best = best_of_all(case, levels)
    # With no margin, the plan's proven bound is below every schedule there is.
    _, exact = plan(case, clear=0.0)
    assert exact.bound <= best + ROUNDING
    # With the margin, the plan carried out for real costs what the planner said.
    built, found = plan(case, clear=CLEAR)
    real = true_cost(case, carry_out(case, built, found))
    assert real is not None
    assert real <= found.cost + ROUNDING
    if real < found.cost - ROUNDING:
        # Only a month that ends inside the margin may cost less than planned.
        assert any(
            just_below_a_limit(r, case.setting) for r in meter(case, carry_out(case, built, found))
        )
    assert real <= best + 2 * ROUNDING
    for i in range(len(case.steps)):
        moves = built.moves
        assert min(found[moves.charge[i]], found[moves.discharge[i]]) < 1e-6
        if case.setting.home.scheme == "kerala-2025-net-billing":
            assert min(found[moves.imported[i]], found[moves.exported[i]]) < 1e-6


ROUNDING = 0.35
"""Rupees. Two bills of up to 15 lines, each rounded to a paisa, and part units dropped."""


def tiny(tariff_id: str, home: Home, choices: Choices, seed: int) -> Tiny:
    """Two steps in each of two months, with the rest of each month already on the meter."""
    rng = random.Random(seed)
    tariff = load(tariff_id)
    battery = Battery(3000, 3000, into=1000 if seed % 2 else 950, out_of=1000 if seed % 2 else 950)
    parts = len(day_bounds(tariff)) - 1
    outside = {}
    first = date(2026, rng.choice((6, 7)), 1)
    steps = []
    for month in (first, next_month(first)):
        units = rng.choice((97, 148, 199, 249, 299, 349, 402)) + rng.random() * 3
        shares = [rng.random() for _ in range(parts)]
        imported = [round(units * s / sum(shares), 3) for s in shares]
        exported = [0.0] * parts
        if home.scheme:
            sent = rng.choice((0.0, 60.0, units - 1.5, units + 40.0))
            exported = [round(sent * s / sum(shares), 3) for s in reversed(shares)]
        used = rng.choice((149, 249, 299, 399)) + rng.random() * 2
        made = max(used - sum(imported) + sum(exported), sum(exported)) if home.scheme else 0.0
        outside[month] = So(tuple(imported), tuple(exported), round(made, 3), 1.0)
        for hour in sorted(rng.sample((9, 10, 12, 18, 19, 21, 23), 2)):
            solar = rng.choice((0.0, 1.2, 2.5)) if home.scheme and hour < 17 else 0.0
            start = datetime(month.year, month.month, 28, hour)
            steps.append(Ahead(start, 60, rng.choice((0.0, 0.4, 1.5)), solar))
    return Tiny(Setting(home, tariff, battery, WEAR, choices), tuple(steps), outside, 1500)


HOMES = [
    ("kerala-lt1", None),
    ("kerala-lt1", "kerala-2025-net-metering"),
    ("kerala-lt1", "kerala-2025-net-billing"),
    ("kerala-lt1", "kerala-2020-net-metering"),
    ("bihar-ds2", None),
    ("bihar-ds2", "bihar-2018-same-zone"),
    ("bihar-ds2", "bihar-2018-any-hour"),
    ("maharashtra-lt1b", None),
    ("maharashtra-lt1b", "maharashtra-2019-net-metering"),
]


@pytest.mark.parametrize("seed", range(4))
@pytest.mark.parametrize(("tariff_id", "scheme"), HOMES)
def test_no_schedule_beats_the_plan(tariff_id: str, scheme: str | None, seed: int) -> None:
    home = Home(
        "three_phase" if seed % 2 else "single_phase",
        5000,
        3000 if scheme else 0,
        scheme,
        on_time_of_day=tariff_id != "kerala-lt1" or seed % 4 == 1,
    )
    choices = Choices("cheap") if seed >= 2 else Choices()
    check(tiny(tariff_id, home, choices, seed), 5)


@pytest.mark.parametrize("seed", range(4))
@pytest.mark.parametrize("scheme", ["kerala-2025-net-billing", "kerala-2025-net-metering"])
def test_a_plan_never_buys_and_sells_at_once(scheme: str, seed: int) -> None:
    """In both homes the equations would gain from it: the peak pays more than the lowest slab
    charges, or a unit sent at 22:00 cancels a dearer one from before 22:00.
    """
    home = Home("three_phase", 5000, 3000, scheme, on_time_of_day=True)
    setting = Setting(home, load("kerala-lt1"), Battery(3000, 3000), WEAR)
    parts = len(day_bounds(setting.tariff)) - 1
    units = 30.0 if "billing" in scheme else 300.0
    seen = So((units / parts,) * parts, (0.0,) * parts, 0.0, 1.0)
    first = datetime(2026, 6, 30, 18 + seed)
    steps = tuple(Ahead(first + timedelta(hours=i), 60, 0.4, 0.0) for i in range(3))
    case = Tiny(setting, steps, {date(2026, 6, 1): seen}, 1500)
    built, found = plan(case, CLEAR)
    for imported, exported in zip(built.moves.imported, built.moves.exported, strict=True):
        assert min(found[imported], found[exported]) < 1e-6
    check(case, 9)


@pytest.mark.parametrize("tariff_id", ["kerala-lt1", "bihar-ds2"])
@pytest.mark.parametrize("units", [49.99, 149.99, 249.99, 299.99, 499.99])
def test_a_home_just_below_a_limit_still_has_a_plan(tariff_id: str, units: float) -> None:
    """It may have no way out of the margin. The plan then counts the month as over the limit."""
    home = Home("single_phase", 3000, on_time_of_day=tariff_id == "bihar-ds2")
    setting = Setting(home, load(tariff_id), Battery(0, 0), WEAR)
    parts = len(day_bounds(setting.tariff)) - 1
    seen = So((units, *[0.0] * (parts - 1)), (0.0,) * parts, 0.0, 2.99)
    steps = (Ahead(datetime(2026, 6, 30, 23), 60, 0.0, 0.0),)
    _, found = plan(Tiny(setting, steps, {date(2026, 6, 1): seen}, 0), CLEAR)
    assert found.cost > 0


def test_a_plan_stays_clear_of_the_next_whole_kw_of_demand() -> None:
    """Bihar bills each started kW. The battery can hold this hour at 4 kW, and the plan stops
    just short of it.
    """
    home = Home("single_phase", 5000, on_time_of_day=True)
    # Wear costs more than the energy saves, so only the demand charge is worth discharging for.
    setting = Setting(home, load("bihar-ds2"), Battery(3000, 3000), wear=20.0)
    parts = len(day_bounds(setting.tariff)) - 1
    seen = So((60.0,) * parts, (0.0,) * parts, 0.0, 1.0)
    steps = (Ahead(datetime(2026, 6, 30, 12), 60, 4.5, 0.0),)
    case = Tiny(setting, steps, {date(2026, 6, 1): seen}, 3000)
    built, found = plan(case, CLEAR)
    assert found[built.moves.imported[0]] == pytest.approx(4 - CLEAR, abs=1e-6)
    built, found = plan(case, 0.0)
    assert found[built.moves.imported[0]] == pytest.approx(4, abs=1e-6)


def test_two_parts_of_a_month_add_up_but_peaks_do_not() -> None:
    both = So((1.0, 2.0), (0.0, 1.0), 4.0, 3.0) + So((1.0, 1.0), (2.0, 0.0), 1.0, 2.0)
    assert both == So((2.0, 3.0), (2.0, 1.0), 5.0, 3.0)


def test_a_peak_that_is_over_counts_as_it_was() -> None:
    """An hour at 3.98 kW is billed as 4, however far the plan stays from limits that are still to
    come. Without this the plan took the fourth kW as lost and let a fifth one be used.
    """
    home = Home("three_phase", 5000, on_time_of_day=True)
    setting = Setting(home, load("bihar-ds2"), Battery(0, 0), WEAR)
    parts = len(day_bounds(setting.tariff)) - 1
    steps = (Ahead(datetime(2026, 6, 30, 23), 60, 0.5, 0.0),)

    def cost(peak_kw: float) -> float:
        seen = So((60.0,) * parts, (0.0,) * parts, 0.0, peak_kw)
        return plan(Tiny(setting, steps, {date(2026, 6, 1): seen}, 0), 0.05)[1].cost

    assert cost(3.98) == pytest.approx(cost(3.5))
    assert cost(4.01) > cost(3.98) + 70


@pytest.mark.parametrize(("load_kw", "sun", "made"), [(0.5, 2.0, 1.5), (0.5, 0.3, 0.3)])
def test_in_a_cut_only_the_sun_that_is_used_is_made(
    load_kw: float, sun: float, made: float
) -> None:
    """The battery here takes 1 kW at most, and it charges since there is a use for it later."""
    home = Home("three_phase", 5000, 3000, "maharashtra-2019-net-metering", on_time_of_day=True)
    setting = Setting(home, load("maharashtra-lt1b"), Battery(3000, 1000), WEAR)
    parts = len(day_bounds(setting.tariff)) - 1
    seen = So((60.0,) * parts, (0.0,) * parts, 0.0, 1.0)
    first = datetime(2026, 6, 30, 17)
    cut, evening = Ahead(first, 60, load_kw, sun, grid=False), first + timedelta(hours=1)
    steps = (cut, Ahead(evening, 60, 2.0, 0.0))
    built, found = plan(Tiny(setting, steps, {date(2026, 6, 1): seen}, 0), 0.0)
    assert found[built.moves.made[0]] == pytest.approx(made)
