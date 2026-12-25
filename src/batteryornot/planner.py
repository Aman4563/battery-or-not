"""Plan the battery and the car against the whole bill, and say what is proven about the plan.

Once a day the rest of the billing month is planned on a forecast. That picks the slab to finish in
and the row of the fixed charge. At every step the next 36 hours are planned again inside that
choice.
"""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from itertools import pairwise
from typing import Protocol, Self

from batteryornot.bill import (
    Bank,
    bill,
    by_price,
    lowest_price,
    next_month,
    scheme_of,
    surplus_rate,
)
from batteryornot.equations import CLEAR, Carried, Flows, MonthCost, month_cost, rupees
from batteryornot.home import HomeYear
from batteryornot.meter import Step, day_bounds, read_meter
from batteryornot.outlook import Outlook, Priced, Schedule, Setting, Worth, wh
from batteryornot.rules import DO_NOTHING, RULES
from batteryornot.sim import CAR_W, MISSED_CAR_RATE, Action, Run, View
from batteryornot.solver import Lin, NoPlan, Problem, Solution, total
from batteryornot.steps import Ahead, CarStay, Moves, add_steps, month_flows, month_of
from batteryornot.tariff import NetBilling, NetMetering, Scaled, Tariff, Zone

WINDOW = timedelta(hours=36)
NODES = 2000
"""The most branches a solve may look at. In trials on made-up homes no solve needed more than 60.
It is not a limit in seconds, so that a busy computer decides the same as an idle one.
"""
DISTANCES = (0.05, 0.1, 0.2, 0.5, 0.02, 0.01, 0.005, 0.002, 0.001, 0.0)
"""How far a month's plan stays from a limit where the bill jumps, in units or kW. They are tried in
this order, until the bill calculator finds the plan to cost little more than the least. The battery
loses up to 1 Wh to rounding in each step, so over a whole month 0.05 can be too close.
"""
HOURLY = (0.02, 0.005, 0.001)
"""The same for the next 36 hours. There are fewer, since that plan is made 24 times a day."""
ENOUGH = 0.25
"""Rupees to which a month's least cost is worked out. The bound allows for it."""
LITTLE = 1.0
"""Rupees that a distance may cost."""
NEAR = 2.0
"""Rupees by which a month's plan may miss the proven least and still be called the best."""
ROUNDING = 0.25
"""Rupees by which a month's bill may be below its equations, since it rounds each line."""


@dataclass(frozen=True)
class So:
    """What the meter has seen in a month outside the steps of a plan, by part of the day."""

    imported: tuple[float, ...]
    exported: tuple[float, ...]
    generated: float = 0.0
    peak_kw: float = 0.0

    def __add__(self, other: Self) -> Self:
        return replace(
            self,
            imported=tuple(a + b for a, b in zip(self.imported, other.imported, strict=True)),
            exported=tuple(a + b for a, b in zip(self.exported, other.exported, strict=True)),
            generated=self.generated + other.generated,
            peak_kw=max(self.peak_kw, other.peak_kw),
        )


class _Meter:
    """Running totals of a month, in kWh, by part of the day."""

    def __init__(self, tariff: Tariff) -> None:
        self.bounds = day_bounds(tariff)
        self.imported = [0.0] * (len(self.bounds) - 1)
        self.exported = [0.0] * (len(self.bounds) - 1)
        self.generated = self.peak_kw = 0.0

    def add(
        self, start: datetime, minutes: int, imported: float, exported: float, made: float
    ) -> None:
        begin = start.hour * 60 + start.minute
        for part, (low, high) in enumerate(pairwise(self.bounds)):
            share = (min(high, begin + minutes) - max(low, begin)) / minutes
            if share > 0:
                self.imported[part] += imported * share
                self.exported[part] += exported * share
        self.generated += made
        self.peak_kw = max(self.peak_kw, imported * 60 / minutes)

    def so(self) -> So:
        return So(tuple(self.imported), tuple(self.exported), self.generated, self.peak_kw)


@dataclass
class Built:
    problem: Problem
    moves: Moves
    months: list[MonthCost]
    cost: Lin


def build(
    setting: Setting,
    steps: Sequence[Ahead],
    stays: Sequence[CarStay],
    stored: Lin,
    carried: Carried,
    outside: dict[date, So],
    worth: Worth,
    *,
    clear: float = CLEAR,
    loose: bool = False,
) -> Built:
    """Write the steps and the bill of every month they touch as equations. `loose` is for a lower
    bound: see `add_steps`. Credit left at the end then counts for nothing, as in a score.
    """
    problem = Problem()
    home, tariff = setting.home, setting.tariff
    moves = add_steps(
        problem,
        steps,
        setting.battery,
        stored,
        stays,
        no_round_trip=[_round_trip_pays(setting, step) for step in steps],
        may_sell=home.scheme is not None,
        loose=loose,
    )
    parts = len(day_bounds(tariff)) - 1
    nothing = So((0.0,) * parts, (0.0,) * parts)
    cost = total(list(moves.discharge)) * setting.wear
    months = []
    month, last = month_of(steps[0].start), month_of(steps[-1].start)
    while month <= last:
        seen = outside.get(month, nothing)
        inside = [i for i, step in enumerate(steps) if month_of(step.start) == month]
        most = max(
            [
                seen.peak_kw,
                *(problem.most(moves.imported[i]) * 60 / steps[i].minutes for i in inside),
            ]
        )
        # The distance is for what is still to come. A peak that is over counts as it was.
        peak = problem.column(most, max(seen.peak_kw - clear, 0.0))
        here = _part(moves, inside)
        flows = month_flows(problem, [steps[i] for i in inside], here, tariff, peak)
        flows = Flows(
            tuple(a + b for a, b in zip(flows.imported, seen.imported, strict=True)),
            tuple(a + b for a, b in zip(flows.exported, seen.exported, strict=True)),
            flows.generated + seen.generated,
            peak,
        )
        priced = month_cost(
            problem, flows, home, tariff, month, setting.choices, carried, clear=clear
        )
        months.append(priced)
        cost += priced.paid
        carried = priced.carried
        month = next_month(month)
    cost = cost - moves.stored[-1] * worth.stored - carried.units * worth.units
    if loose:
        for stay in stays:
            missed = -total(list(moves.car[stay.arrive : stay.leave])) + stay.need
            cost += missed * rupees(MISSED_CAR_RATE)
    else:
        cost -= carried.credit
    problem.cost(cost)
    return Built(problem, moves, months, cost)


def _part(moves: Moves, inside: Sequence[int]) -> Moves:
    return replace(
        moves,
        imported=tuple(moves.imported[i] for i in inside),
        exported=tuple(moves.exported[i] for i in inside),
        made=tuple(moves.made[i] for i in inside),
    )


def _round_trip_pays(setting: Setting, step: Ahead) -> bool:
    """Whether equations that buy and sell in this same step could show a gain.

    No meter would record it: it sees only the difference. Net billing can pay more for a unit than
    the lowest slab charges. Kerala's 2025 net metering sets exports against the dearest hours of a
    wider block, so a unit bought and sent in a cheaper hour of that block would seem to gain.
    """
    home, tariff = setting.home, setting.tariff
    scheme = scheme_of(home, tariff)
    begin = step.start.hour * 60 + step.start.minute
    end = begin + step.minutes

    def touches(zone: Zone) -> bool:
        return any(begin < p.end and end > p.start for p in zone.periods)

    if isinstance(scheme, NetBilling):
        rate = scheme.export_rate
        if scheme.peak and begin < scheme.peak.end and end > scheme.peak.start:
            rate = rate * scheme.peak.percent // 100
        return rate > lowest_price(tariff)
    if (
        not isinstance(scheme, NetMetering)
        or not isinstance(scheme.netting, Scaled)
        or not (home.on_time_of_day and scheme.time_of_day)
        or setting.choices.cancel_first == "cheap"
    ):
        return False
    dearest_first = by_price(tariff, setting.choices)
    rank = {zone.id: dearest_first.index(zone.id) for zone in tariff.zones}
    here = max(rank[zone.id] for zone in tariff.zones if touches(zone))
    inside = [
        rank[zone.id]
        for block in scheme.netting.zones
        if touches(block)
        for zone in tariff.zones
        if any(a.start < b.end and b.start < a.end for a in zone.periods for b in block.periods)
    ]
    return here > min(inside)


@dataclass(frozen=True)
class Claim:
    """What is proven about a plan, and what is not. There are two for a plan, and never more."""

    proven: str
    not_proven: str


MONTH_PLAN = Claim(
    "For this forecast, no schedule costs over Rs 2 less than this one does by the bill "
    "calculator, up to the end that the plan states. Units that are left then count at the worth "
    "that it states, credit in full, and energy in the battery for nothing. Every slab branch was "
    "solved to a proven optimum, the branches cover every case, and that solve kept no distance "
    "from any limit.",
    "Nothing about the real future.",
)
NEXT_36_HOURS = Claim(
    "The best schedule for the import allowance and end value it was given, among those that stay "
    "as far from every limit as the plan says.",
    "Not that the allowance was right for the month.",
)


@dataclass(frozen=True)
class Proof:
    cost: float
    """What the plan costs."""
    bound: float
    """What no schedule can cost less than."""
    complete: bool
    """Whether the solver finished."""
    distance: float
    """How far the plan stays from a limit where the bill jumps: one of `DISTANCES`."""

    @property
    def gap(self) -> float:
        return self.cost - self.bound


Picked = Mapping[date, Mapping[str, bool]]


@dataclass(frozen=True)
class PeriodPlan:
    """The plan for the rest of a billing month. Close to its end the next month is in it too."""

    proof: Proof
    """The cost is what the simulator and the bill calculator make of the plan. The bound is from
    a solve that keeps no distance from limits.
    """
    covers: bool
    """Whether the forecast goes to the end of a month, and holds nothing that the equations
    leave out: a power cut, or a battery that is below its reserve.
    """
    picked: Picked
    """The slab and the row of the fixed charge in which the plan ends each month."""
    until: datetime
    """The plan and its claim go from the first step up to here: the end of the month, or of the
    next one in the last days of a month.
    """
    unit_worth: float
    """Rupees that a solar unit left at `until` counts for. Credit counts in full, and energy in the
    battery for nothing.
    """

    @property
    def claim(self) -> Claim | None:
        """None unless it can be shown. A cost below the bound would mean a wrong bound."""
        shown = self.proof.complete and self.covers and -0.01 <= self.proof.gap <= NEAR
        return MONTH_PLAN if shown else None


@dataclass(frozen=True)
class NextPlan:
    """The plan for the next 36 hours, inside the plan for the month."""

    proof: Proof
    inside: PeriodPlan | None
    """None if the month's plan could not be kept, or there was none."""
    covers: bool = True
    """As in `PeriodPlan`."""

    @property
    def claim(self) -> Claim | None:
        return NEXT_36_HOURS if self.proof.complete and self.inside and self.covers else None


class Forecast(Protocol):
    def see(self, view: View) -> None:
        """Called once at every step, before anything is asked."""

    def ahead(self, view: View, until: datetime) -> tuple[list[Ahead], list[CarStay]]:
        """The steps after this one. Stays count from the first of them."""


@dataclass
class _Day:
    """What the daily plan hands to the hourly one."""

    start: datetime
    end: datetime
    """The end of the last month that is planned."""
    plan: PeriodPlan | None = None
    price: Mapping[datetime, float] = field(default_factory=dict)
    """The worth of a stored kWh at the end of each step."""


class Planner:
    """A controller for `simulate`. It sees only the view and its own forecast.

    At every step it prices the new plan, the plan it already has and doing nothing. The simulator
    and the bill calculator do that, up to the end of the month. The cheapest one is carried out.
    So if the forecast comes true, the period costs no more than doing nothing. If it is wrong, the
    period can cost more.
    """

    def __init__(self, setting: Setting, forecast: Forecast, *, nodes: int = NODES) -> None:
        self.setting = setting
        self.forecast = forecast
        self.nodes = nodes
        self.period: PeriodPlan | None = None
        self.next: NextPlan | None = None
        """None in a power cut, and when the plan that was already there stayed the cheapest."""
        self.failures = 0
        """Steps for which the solver found no plan. The best simple rule stood in."""
        self.released = 0
        """Steps for which the month's plan could not be kept, so they were planned without it."""
        self.unfinished = 0
        """Solves that stopped at the limit."""
        self.expected = 0.0
        """What the period costs, less the worth of units that are left at its end."""
        self._month: date | None = None
        self._steps: list[Step] = []
        self._meter = _Meter(setting.tariff)
        self._seen = 0
        self.bank = Bank()
        self._had_surplus = False
        self._day: _Day | None = None
        self._schedule: Schedule = {}

    def decide(self, view: View) -> Action:
        self._close_step(view)
        self.forecast.see(view)
        self.next = None
        if not view.grid:
            return Action()
        new_day = self._day is None or self._day.start.date() != view.now.date()
        day = _Day(view.now, self._horizon(view.now)) if new_day or not self._day else self._day
        outlook = self._outlook(view, day.end)
        best, nothing = outlook.follow(self._schedule), outlook.price(DO_NOTHING)
        if nothing.no_dearer(best):
            best = nothing
        if new_day:
            best = self._plan_day(outlook, day, best)
            self._day, self.period = day, day.plan
        best = self._plan_window(outlook, day, best)
        self._schedule, self.expected = best.schedule, best.rupees
        first = best.run.steps[0]
        return Action(first.battery_wh, first.car_wh)

    def _horizon(self, now: datetime) -> datetime:
        """The end of the month. Close to it the next month is planned as well, since the car can
        wait for that month, and what waits is not free.
        """
        month = next_month(month_of(now))
        end = datetime.combine(month, datetime.min.time())
        after = datetime.combine(next_month(month), datetime.min.time())
        if end - now >= WINDOW + timedelta(days=1):
            return end
        tariff = self.setting.tariff
        known = tariff.applies_on(month) and tariff.applies_on(after.date() - timedelta(days=1))
        return after if known else end

    def _close_step(self, view: View) -> None:
        """Move the steps that are over to the meter, and close every month that is over."""
        while self._seen < len(view.past):
            step = view.past[self._seen]
            self._seen += 1
            self._close_month_before(month_of(step.start))
            made = step.solar_wh
            if not step.grid:
                # In a cut only the sun that the home and the battery took was made.
                took = max(step.load_wh + step.battery_wh, 0)
                made = min(made, took) if self.setting.battery.capacity_wh else 0
            self._steps.append(
                Step(step.start, view.minutes, step.imported_wh, step.exported_wh, made)
            )
            self._meter.add(
                step.start,
                view.minutes,
                step.imported_wh / 1000,
                step.exported_wh / 1000,
                made / 1000,
            )
        self._close_month_before(month_of(view.now))

    def _close_month_before(self, month: date) -> None:
        if self._month and month != self._month:
            home, tariff, choices = self.setting.home, self.setting.tariff, self.setting.choices
            readings = read_meter(self._steps, tariff)
            closed = bill(readings, home, tariff, self.bank, choices)
            self._had_surplus = closed.bank.wh > 0
            self.bank = Bank() if self._month.month == 3 else closed.bank
            self._steps, self._meter = [], _Meter(tariff)
            self._day = self.period = None
        self._month = month

    def _worth(self) -> Worth:
        """The worth of what is left when the plan ends. Stored energy has none. That end is over a
        day away, except where the tariff itself ends, and the steps before it are planned again
        with more time after them.
        """
        home, tariff = self.setting.home, self.setting.tariff
        lowest = rupees(lowest_price(tariff))
        units = lowest
        scheme = scheme_of(home, tariff)
        if self._had_surplus and isinstance(scheme, NetMetering):
            units = rupees(surplus_rate(home, scheme) or 0)
        return Worth(0.0, units)

    def _carried(self) -> Carried:
        return Carried(Lin(const=self.bank.wh / 1000), Lin(const=self.bank.paise / 100))

    def _outlook(self, view: View, until: datetime) -> Outlook:
        now = Ahead(view.now, view.minutes, view.load_wh / 1000, view.solar_wh / 1000)
        later, stays = self.forecast.ahead(view, until)
        steps = [now, *later]
        plugged = []
        if view.car:
            leave = (view.car.leaves - view.now) // timedelta(minutes=view.minutes)
            plugged = [CarStay(0, leave, view.car.need_wh / 1000)]
        busy = plugged[0].leave if plugged else 1
        shifted = [CarStay(max(s.arrive + 1, busy), s.leave + 1, s.need) for s in stays]
        # What a car needs after the end of the forecast has no price, so it is needed before then.
        ending = [replace(s, leave=min(s.leave, len(steps))) for s in [*plugged, *shifted]]
        most = CAR_W * view.minutes / 60_000
        kept = [
            replace(s, need=min(s.need, most * (s.leave - s.arrive)))
            for s in ending
            if s.leave > s.arrive
        ]
        return Outlook(self.setting, view, steps, kept, self._steps, self.bank, self._worth())

    def _exact(self, outlook: Outlook, steps: Sequence[Ahead]) -> bool:
        """Whether the equations leave out nothing that the simulator would do in these steps."""
        ready = outlook.view.stored_wh >= self.setting.battery.keep_wh
        return ready and all(step.grid for step in steps)

    def _solve(self, problem: Problem, gap: float = 1e-6) -> Solution | None:
        try:
            found = problem.solve(nodes=self.nodes, gap=gap)
        except NoPlan:
            return None
        self.unfinished += not found.complete
        return found

    def _plan_day(self, outlook: Outlook, day: _Day, best: Priced) -> Priced:
        """First the least that the month can cost, with no distance from limits. Then the same
        slabs at a distance, if that costs little. The bill calculator has the last word.
        """

        def built(clear: float) -> Built:
            return build(
                self.setting,
                outlook.steps,
                outlook.stays,
                Lin(const=outlook.view.stored_wh / 1000),
                self._carried(),
                {month_of(day.start): self._meter.so()},
                outlook.worth,
                clear=clear,
            )

        least_built = built(0.0)
        least = self._solve(least_built.problem, ENOUGH)
        if not least:
            return best
        nearest: tuple[Priced, Built, Solution, float] | None = None
        for distance in DISTANCES:
            at = built(distance)
            # With every choice made, this is a quick solve, and it gives prices as well.
            if len(at.problem.low) != len(least_built.problem.low):
                continue
            at.problem.without_switches(least)
            found = self._solve(at.problem)
            if not found:
                continue
            priced = outlook.follow(_schedule(outlook.steps, at.moves, found))
            if not nearest or priced.rupees < nearest[0].rupees:
                nearest = priced, at, found, distance
            if priced.rupees <= least.cost + LITTLE:
                break
        if not nearest:
            return best
        priced, at, found, distance = nearest
        if priced.no_dearer(best):
            best = priced
        bound = least.bound - ROUNDING * len(least_built.months)
        proof = Proof(best.rupees, bound, least.complete, distance)
        end = outlook.steps[-1].start + timedelta(minutes=outlook.view.minutes)
        whole = end.day == 1 and end.hour == end.minute == 0
        covers = whole and self._exact(outlook, outlook.steps)
        day.plan = PeriodPlan(proof, covers, _picked(least_built, least), end, outlook.worth.units)
        day.price = {
            step.start: -found.prices[row]
            for step, row in zip(outlook.steps, at.moves.rows, strict=True)
        }
        return best

    def _plan_window(self, outlook: Outlook, day: _Day, best: Priced) -> Priced:
        """Plan the next hours in the slabs of the month's plan. If that can't be done, pick
        again. After these hours the best plan so far goes on.
        """
        for plan in (day.plan, None) if day.plan else (None,):
            near: tuple[Priced, NextPlan] | None = None
            # Without the slabs of the month one try is enough. The plan so far is still there.
            for distance in HOURLY if plan else HOURLY[:1]:
                tried = self._try_window(outlook, day, best, plan, distance)
                if tried and (not near or tried[0].rupees < near[0].rupees):
                    near = tried
                if near and near[0].rupees <= best.rupees + LITTLE:
                    break
            if near:
                self.released += plan is None and day.plan is not None
                if near[0].no_dearer(best):
                    best, self.next = near
                return best
        self.failures += 1
        can = self.setting.home.scheme is not None
        rules = [outlook.price(rule) for rule in RULES if can or not rule.export]
        for rule in sorted(rules, key=lambda priced: priced.rupees):
            if rule.no_dearer(best):
                return rule
        return best

    def _try_window(
        self, outlook: Outlook, day: _Day, best: Priced, plan: PeriodPlan | None, distance: float
    ) -> tuple[Priced, NextPlan] | None:
        count = min(WINDOW // timedelta(minutes=outlook.view.minutes), len(outlook.steps))
        steps, after = outlook.steps[:count], best.run.meter()[count:]
        stays = [_inside(stay, count, best.run) for stay in outlook.stays if stay.arrive < count]
        outside = {month_of(day.start): self._meter.so()}
        last = month_of(steps[-1].start)
        rest = _Meter(self.setting.tariff)
        for step in after:
            if month_of(step.start) != last:
                break
            made = (step.generated or 0) / 1000
            rest.add(step.start, step.minutes, step.imported / 1000, step.exported / 1000, made)
        outside[last] = outside[last] + rest.so() if last in outside else rest.so()
        worth = outlook.worth
        if count < len(outlook.steps):
            worth = replace(worth, stored=day.price.get(steps[-1].start, worth.stored))
        built = build(
            self.setting,
            steps,
            stays,
            Lin(const=outlook.view.stored_wh / 1000),
            self._carried(),
            outside,
            worth,
            clear=distance,
        )
        if plan and not _hold(built, plan.picked):
            return None
        found = self._solve(built.problem)
        if not found:
            return None
        schedule = {**best.schedule, **_schedule(steps, built.moves, found)}
        proof = Proof(found.cost, found.bound, found.complete, distance)
        plan_made = NextPlan(proof, plan, self._exact(outlook, steps))
        return outlook.follow(schedule), plan_made


def _picked(built: Built, found: Solution) -> Picked:
    return {
        month.month: {name: found[on] > 0.5 for name, on in month.choices} for month in built.months
    }


def _hold(built: Built, picked: Picked) -> bool:
    """Keep to these slabs. False if one of them isn't there, since the home can't reach it."""
    for month in built.months:
        names = dict(month.choices)
        for name, chosen in picked.get(month.month, {}).items():
            if name in names:
                built.problem.fix(names[name], float(chosen))
            elif chosen:
                return False
    return True


def _schedule(steps: Sequence[Ahead], moves: Moves, found: Solution) -> Schedule:
    asked = zip(steps, moves.charge, moves.discharge, moves.car, strict=True)
    return {
        step.start: Action(_moved(found[charge] - found[discharge]), wh(found[car]))
        for step, charge, discharge, car in asked
    }


def _moved(kwh: float) -> int:
    """What the battery is asked to do, in whole watt-hours. What a charge adds is rounded down, so
    the charge is rounded up. The solver is off by up to a thousandth of a watt-hour, and that
    doesn't make another one.

    An hour at full power can't be asked for more. It may still add a little less than was planned,
    always under one watt-hour.
    """
    return math.ceil(kwh * 1000 - 0.001) if kwh > 0 else wh(kwh)


def _inside(stay: CarStay, end: int, run: Run) -> CarStay:
    """The part of a stay before a step. It needs what the plan so far gives the car by then, and
    never less than what can't wait. So energy that waits is energy that the plan has room for.
    """
    if stay.leave <= end:
        return stay
    given = sum(step.car_wh for step in run.steps[stay.arrive : end]) / 1000
    most = CAR_W * run.home.minutes / 60_000
    return CarStay(stay.arrive, end, max(given, stay.need - most * (stay.leave - end)))


class SameAsYesterday:
    """Expects every later day to repeat the last 24 hours, its car stay included."""

    def __init__(self) -> None:
        self._load: dict[tuple[int, int], float] = {}
        self._solar: dict[tuple[int, int], float] = {}
        self._stay: tuple[datetime, datetime, float] | None = None

    def see(self, view: View) -> None:
        key = (view.now.hour, view.now.minute)
        self._load[key] = view.load_wh / 1000
        self._solar[key] = view.solar_wh / 1000
        if view.car and (self._stay is None or self._stay[1] != view.car.leaves):
            self._stay = (view.now, view.car.leaves, view.car.need_wh / 1000)

    def ahead(self, view: View, until: datetime) -> tuple[list[Ahead], list[CarStay]]:
        length = timedelta(minutes=view.minutes)
        steps = []
        at = first = view.now + length
        while at < until:
            key = (at.hour, at.minute)
            load, solar = self._load.get(key, view.load_wh / 1000), self._solar.get(key, 0.0)
            steps.append(Ahead(at, view.minutes, load, solar))
            at += length
        stays: list[CarStay] = []
        if self._stay and view.now - self._stay[0] <= timedelta(days=2):
            arrive, leave, need = self._stay
            while arrive < until:
                arrive, leave = arrive + timedelta(days=1), leave + timedelta(days=1)
                if first <= arrive < until:
                    stays.append(
                        CarStay((arrive - first) // length, (leave - first) // length, need)
                    )
        return steps, _apart(stays)


def _apart(stays: list[CarStay]) -> list[CarStay]:
    """Stays longer than a day would overlap when repeated, so each ends where the next starts."""
    starts = [stay.arrive for stay in stays[1:]]
    ends = [*map(min, (stay.leave for stay in stays), starts), *(s.leave for s in stays[-1:])]
    return [replace(stay, leave=end) for stay, end in zip(stays, ends, strict=True)]


class Known:
    """Knows the whole year. It is only for tests, and to measure what not knowing costs."""

    def __init__(self, home: HomeYear, solar_w: int) -> None:
        self.home = home
        self.solar_w = solar_w

    def see(self, view: View) -> None:
        pass

    def ahead(self, view: View, until: datetime) -> tuple[list[Ahead], list[CarStay]]:
        home, length = self.home, timedelta(minutes=view.minutes)
        first = len(view.past) + 1
        end = min((until - home.start) // length, len(home.load))
        steps = [
            Ahead(
                home.start + length * i,
                view.minutes,
                home.load[i] / 1000,
                (home.sun[i] * self.solar_w // 1000) / 1000,
                home.grid[i],
            )
            for i in range(first, end)
        ]
        stays = [
            CarStay(car.arrive - first, car.leave - first, car.need_wh / 1000)
            for car in home.cars
            if first <= car.arrive < end
        ]
        return steps, stays
