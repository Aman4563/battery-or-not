"""The equations must price a month exactly as the bill calculator does."""

import random
from dataclasses import replace
from datetime import date
from typing import Any

import pytest

from batteryornot.bill import Bank, Choices, Home, next_month, year
from batteryornot.equations import Carried, Flows, month_cost
from batteryornot.meter import Readings, day_bounds
from batteryornot.solver import Lin, Problem, Solution
from batteryornot.tariff import Tariff, load, tariff_ids

SCHEMES = [(i, None) for i in tariff_ids()] + [
    (i, s.id) for i in tariff_ids() for s in load(i).solar
]


def random_home(tariff_id: str, scheme: str | None, rng: random.Random) -> Home:
    big = rng.random() < 0.4
    return Home(
        phase="three_phase" if big or rng.random() < 0.5 else "single_phase",
        contract_w=rng.randrange(12_000, 20_000, 500) if big else rng.randrange(5000, 12_000, 500),
        solar_w=(12_000 if big else rng.choice((2000, 3000, 5000))) if scheme else 0,
        scheme=scheme,
        prepaid=rng.random() < 0.5,
        urban=rng.random() < 0.5,
        on_time_of_day=tariff_id == "bihar-ds2" or rng.random() < 0.7,
        fixed_per_kw=rng.random() < 0.3,
        earlier_solar=rng.random() < 0.5,
    )


def random_choices(rng: random.Random) -> Choices:
    order: Any = rng.choice(("dear", "cheap"))
    end: Any = rng.choice(("last_known", "nothing"))
    support: Any = rng.choice(("billed", "not_yet"))
    march: Any = rng.choice(("not_taken", "taken"))
    kept: Any = rng.choice(("all_exports", "after_netting"))
    return Choices(order, end, support, march, kept)


def random_reading(tariff: Tariff, month: date, rng: random.Random, *, solar: bool) -> Readings:
    bounds = day_bounds(tariff)
    parts = range(len(bounds) - 1)
    top, out = rng.choice((5_000, 60_000, 150_000)), rng.choice((5_000, 60_000, 200_000))
    exported = tuple(rng.randrange(out) if solar else 0 for _ in parts)
    imported = tuple(rng.randrange(top) for _ in parts)
    made = sum(exported) + (rng.randrange(top) if solar else 0)
    return Readings(month, bounds, imported, exported, rng.randrange(1, 15_000), made)


def fixed(problem: Problem, amount: float, *, loose: bool) -> Lin:
    """A column that must equal the amount. Loose limits make the switches do the work."""
    column = problem.column(amount + (300 if loose else 0))
    problem.equal(column, amount)
    return column


def solve_year(
    months: list[Readings], home: Home, tariff: Tariff, choices: Choices, *, loose: bool
) -> tuple[Solution, Lin, Carried]:
    problem, carried, paid = Problem(), Carried(), Lin()
    for reading in months:
        flows = Flows(
            tuple(fixed(problem, wh / 1000, loose=loose) for wh in reading.imported),
            tuple(fixed(problem, wh / 1000, loose=loose) for wh in reading.exported),
            Lin(const=(reading.generated or 0) / 1000),
            Lin(const=reading.peak_w / 1000),
        )
        cost = month_cost(problem, flows, home, tariff, reading.month, choices, carried)
        problem.cost(cost.paid)
        paid += cost.paid
        carried = cost.carried
    # What is left at the end needs some worth, or the solver may price the last month too high.
    problem.cost((carried.units + carried.credit) * -TINY)
    return problem.solve(), paid, carried


TINY = 1e-4
ROUNDING = 0.15
"""Rupees a month. A bill has up to 15 lines, each rounded to a paisa, and drops part units."""


@pytest.mark.parametrize("loose", [False, True])
@pytest.mark.parametrize(("tariff_id", "scheme"), SCHEMES)
def test_equations_match_the_bill(tariff_id: str, scheme: str | None, loose: bool) -> None:
    tariff, rng = load(tariff_id), random.Random(f"{tariff_id} {scheme}")
    for _ in range(12 if loose else 40):
        home, choices = random_home(tariff_id, scheme, rng), random_choices(rng)
        month, months = date(2027, 1, 1), []
        for _ in range(3):
            months.append(random_reading(tariff, month, rng, solar=scheme is not None))
            month = next_month(month)
        months = months[: rng.randrange(1, 4)]
        expected = year(months, home, tariff, choices)
        solution, paid, carried = solve_year(months, home, tariff, choices, loose=loose)
        context = f"{home} {choices} {months}"
        assert solution.complete
        gap = abs(solution[paid] - expected.total / 100)
        assert gap <= ROUNDING * len(months), context
        assert solution[carried.units] == pytest.approx(expected.bank.wh / 1000, abs=0.05), context
        assert solution[carried.credit] == pytest.approx(expected.bank.paise / 100, abs=0.5)


def test_a_dearer_reading_is_never_hidden_by_the_solver() -> None:
    """With free choice among switches, the solver must still not find a cheaper false bill."""
    tariff = load("kerala-lt1")
    home = Home("single_phase", 5000)
    for units, rupees in ((250, 1741.75), (251, 2089.68), (300, 2453.50), (301, 2762.36)):
        reading = replace(
            random_reading(tariff, date(2026, 6, 1), random.Random(1), solar=False),
            imported=(0, units * 1000, 0, 0, 0, 0),
        )
        solution, paid, _ = solve_year([reading], home, tariff, Choices(), loose=True)
        assert solution[paid] == pytest.approx(rupees, abs=0.02)
        assert year([reading], home, tariff).bank == Bank()
