"""The steps of a home as equations: battery, car and meter. Energy is in kWh."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from itertools import pairwise

from batteryornot.equations import Flows
from batteryornot.home import Battery
from batteryornot.meter import day_bounds
from batteryornot.sim import CAR_W
from batteryornot.solver import Lin, Problem, total
from batteryornot.tariff import Tariff

REFILL_STEPS = 48
"""How many steps may be the one in which a battery gets back above its reserve."""


@dataclass(frozen=True)
class Ahead:
    """One step that is planned for: known now, or expected."""

    start: datetime
    minutes: int
    load: float
    solar: float
    grid: bool = True


@dataclass(frozen=True)
class CarStay:
    """A car plugged in from one step up to another. Its need must be met if there is time."""

    arrive: int
    leave: int
    need: float
    least: float | None = None
    """The least that it may get instead, where a power cut can leave it short."""


@dataclass(frozen=True)
class Moves:
    """The solver's columns for each step. Charge and discharge are as seen by the house."""

    charge: tuple[Lin, ...]
    discharge: tuple[Lin, ...]
    car: tuple[Lin, ...]
    imported: tuple[Lin, ...]
    exported: tuple[Lin, ...]
    stored: tuple[Lin, ...]
    """Energy in the battery at the start of each step, and after the last one."""
    rows: tuple[int, ...]
    """For each step, the row that says how the stored energy changes. None if `loose`."""
    made: tuple[Lin, ...]
    """Solar units made. In a cut that is what the house and the battery take, as in `simulate`."""


def add_steps(
    problem: Problem,
    steps: Sequence[Ahead],
    battery: Battery,
    stored: Lin,
    stays: Sequence[CarStay],
    *,
    no_round_trip: Sequence[bool] | None = None,
    may_sell: bool = True,
    loose: bool = False,
) -> Moves:
    """Without `may_sell` the battery never feeds the grid. With `loose` the battery may also lose
    energy, or use what is held back for cuts. A lower bound needs that, to allow everything that
    the simulator can do.

    No_round_trip marks the steps where the grid pays more than it may charge. There a switch stops
    the plan from buying and selling at once.
    """
    into, out_of = battery.into / 1000, battery.out_of / 1000
    capacity, keep = battery.capacity_wh / 1000, battery.keep_wh / 1000
    charges, discharges, cars, imports, exports, levels = [], [], [], [], [], [stored]
    rows: list[int] = []
    made: list[Lin] = []
    floor = max(problem.least(stored), 0.0)
    # A battery that is below its reserve, after a cut, gives nothing until it is above it again.
    refills = not loose and floor < keep and all(step.grid for step in steps)
    full = Lin()
    for i, step in enumerate(steps):
        most = battery.power_w * step.minutes / 60_000
        charge, discharge = problem.column(most), problem.column(most)
        car = problem.column(CAR_W * step.minutes / 60_000) if _plugged(stays, i) else Lin()
        imported = problem.column(step.load + problem.most(car) + most)
        exported = problem.column(step.solar + (most if may_sell else 0.0))
        flow = car + charge - discharge + step.load - step.solar
        if step.grid:
            problem.equal(imported - exported, flow)
        else:
            # In a cut nothing passes the meter. The battery gets only what the house leaves over.
            problem.at_most(imported + exported + car, 0.0)
            problem.at_most(charge, max(step.solar - step.load, 0.0))
        if no_round_trip and no_round_trip[i] and step.grid:
            buying = problem.switch()
            problem.zero_unless(imported, buying)
            problem.zero_unless(exported, 1 + buying * -1)
        level = problem.column(capacity, 0.0 if loose or not step.grid else min(keep, floor))
        after = levels[-1] + charge * into - discharge * (1 / out_of)
        if loose:
            problem.at_most(level, after)
        else:
            rows.append(problem.equal(level, after))
        if step.grid:
            made.append(Lin(const=step.solar))
        else:
            made.append(charge + (min(step.solar, step.load) if battery.capacity_wh else 0.0))
        charges.append(charge)
        discharges.append(discharge)
        cars.append(car)
        imports.append(imported)
        exports.append(exported)
        levels.append(level)
        if refills:
            if i < REFILL_STEPS:
                now_full = problem.switch()
                problem.at_most(full, now_full)
                full = now_full
            problem.at_most(discharge, full * most)
            problem.at_most(full * keep, level)
    for stay in stays:
        inside = cars[stay.arrive : stay.leave]
        possible = sum(
            problem.most(c) for c, s in zip(inside, steps[stay.arrive :], strict=False) if s.grid
        )
        need = min(stay.need, possible)
        if stay.least is None:
            problem.equal(total(inside), need)
        else:
            problem.at_most(total(inside), need)
            problem.at_most(Lin(const=min(stay.least, need)), total(inside))
    return Moves(
        tuple(charges),
        tuple(discharges),
        tuple(cars),
        tuple(imports),
        tuple(exports),
        tuple(levels),
        tuple(rows),
        tuple(made),
    )


def _plugged(stays: Sequence[CarStay], step: int) -> bool:
    return any(stay.arrive <= step < stay.leave for stay in stays)


def month_flows(
    problem: Problem, steps: Sequence[Ahead], moves: Moves, tariff: Tariff, peak: Lin
) -> Flows:
    """What passes the meter in these steps, which are all in one month."""
    bounds = day_bounds(tariff)
    parts = range(len(bounds) - 1)
    imported: list[list[Lin]] = [[] for _ in parts]
    exported: list[list[Lin]] = [[] for _ in parts]
    for step, came, went in zip(steps, moves.imported, moves.exported, strict=True):
        begin = step.start.hour * 60 + step.start.minute
        for part, (low, high) in enumerate(pairwise(bounds)):
            share = (min(high, begin + step.minutes) - max(low, begin)) / step.minutes
            if share > 0:
                imported[part].append(came * share)
                exported[part].append(went * share)
        problem.at_most(came * (60 / step.minutes), peak)
    return Flows(
        tuple(_column(problem, amounts) for amounts in imported),
        tuple(_column(problem, amounts) for amounts in exported),
        total(list(moves.made)),
        peak,
    )


def _column(problem: Problem, amounts: list[Lin]) -> Lin:
    """One column for a long sum, so that the rows that use it stay short."""
    amount = total(amounts)
    if not amount.terms:
        return amount
    column = problem.column(max(problem.most(amount), 0.0))
    problem.equal(column, amount)
    return column


def month_of(moment: datetime) -> date:
    return moment.date().replace(day=1)
