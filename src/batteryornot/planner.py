"""Plan the battery and the car against the whole bill, and say what is proven about the plan.

Once a day the rest of the billing month is planned on a forecast. That picks the slab to finish in
and the row of the fixed charge. At every step the next 36 hours are planned again inside that
choice.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from itertools import pairwise
from typing import Protocol, Self

from batteryornot.bill import (
    Bank,
    Choices,
    Home,
    bill,
    by_price,
    lowest_price,
    next_month,
    scheme_of,
    surplus_rate,
)
from batteryornot.equations import CLEAR, Carried, Flows, MonthCost, month_cost, rupees
from batteryornot.home import Battery, HomeYear
from batteryornot.meter import Step, day_bounds, read_meter
from batteryornot.sim import CAR_W, Action, View
from batteryornot.solver import Lin, NoPlan, Problem, Solution, total
from batteryornot.steps import Ahead, CarStay, Moves, add_steps, month_flows, month_of
from batteryornot.tariff import NetBilling, NetMetering, Scaled, Tariff, Zone

WINDOW = timedelta(hours=36)
NODES = 2000
"""The most branches a solve may look at. In trials on made-up homes no solve needed more than 60.
It is not a limit in seconds, so that a busy computer decides the same as an idle one.
"""
MONTH_CLEAR = 0.05
"""The daily plan stays further from a limit, so that the hourly one has room for rounding."""


@dataclass(frozen=True)
class Setting:
    """What stays the same for a home."""

    home: Home
    tariff: Tariff
    battery: Battery
    wear: float
    """Rupees for each kWh that the battery gives."""
    choices: Choices = field(default_factory=Choices)


@dataclass(frozen=True)
class Worth:
    """What is left at the end of a plan is worth, in rupees for each kWh."""

    stored: float
    units: float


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
) -> Built:
    """Write the steps and the bill of every month they touch as equations."""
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
        peak = problem.column(most, seen.peak_kw)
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
    cost = cost - moves.stored[-1] * worth.stored - carried.units * worth.units - carried.credit
    problem.cost(cost)
    return Built(problem, moves, months, cost)


def _part(moves: Moves, inside: Sequence[int]) -> Moves:
    return replace(
        moves,
        imported=tuple(moves.imported[i] for i in inside),
        exported=tuple(moves.exported[i] for i in inside),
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
    "The daily solve covers the rest of the billing period. Every slab branch is solved to a "
    "proven optimum and the branches cover every case. So the cheapest one is the best plan for "
    "the forecast of the rest of the period.",
    "Nothing about the real future.",
)
NEXT_36_HOURS = Claim(
    "The best schedule for the import allowance and end value it was given.",
    "Not that the allowance was right for the month.",
)


@dataclass(frozen=True)
class Proof:
    """What the solver reached. The claims are about the problem it was given, which stays `CLEAR`
    below every limit where the bill jumps, and the plan for the month `MONTH_CLEAR`.
    """

    cost: float
    bound: float
    complete: bool

    @property
    def gap(self) -> float:
        """Rupees between the plan and the least that the solver has not ruled out."""
        return self.cost - self.bound


@dataclass(frozen=True)
class PeriodPlan:
    """The plan for the rest of a billing month."""

    proof: Proof
    reaches_end: bool
    """Whether the forecast covers the rest of the month."""
    picked: dict[str, bool]
    """The slab and the row of the fixed charge in which the plan ends the month."""

    @property
    def claim(self) -> Claim | None:
        """None if the solve did not finish or did not reach the end of the month."""
        return MONTH_PLAN if self.proof.complete and self.reaches_end else None


@dataclass(frozen=True)
class NextPlan:
    """The plan for the next 36 hours, inside the plan for the month."""

    proof: Proof
    inside: PeriodPlan | None
    """None if the month's plan could not be kept, or there was none."""

    @property
    def claim(self) -> Claim | None:
        return NEXT_36_HOURS if self.proof.complete and self.inside else None


class Forecast(Protocol):
    def see(self, view: View) -> None:
        """Called once at every step, before anything is asked."""

    def ahead(self, view: View, until: datetime) -> tuple[list[Ahead], list[CarStay]]:
        """The steps after this one. Stays count from the first of them."""


@dataclass
class _Day:
    """What the daily plan hands to the hourly one."""

    plan: PeriodPlan
    start: datetime
    after: list[So]
    """What passes the meter from each step to the end of the plan."""
    price: list[float]
    """The worth of a stored kWh at the end of each step."""


class Planner:
    """A controller for `simulate`. It sees only the view and its own forecast."""

    def __init__(self, setting: Setting, forecast: Forecast, *, nodes: int = NODES) -> None:
        self.setting = setting
        self.forecast = forecast
        self.nodes = nodes
        self.period: PeriodPlan | None = None
        self.next: NextPlan | None = None
        self.failures = 0
        """Steps for which the solver found no plan. A simple rule stood in."""
        self.released = 0
        """Steps for which the month's plan could not be kept, so they were planned without it."""
        self.unfinished = 0
        """Solves that stopped at the limit."""
        self._month: date | None = None
        self._steps: list[Step] = []
        self._meter = _Meter(setting.tariff)
        self._seen = 0
        self.bank = Bank()
        self._had_surplus = False
        self._day: _Day | None = None

    def decide(self, view: View) -> Action:
        self._close_step(view)
        self.forecast.see(view)
        if not view.grid:
            return Action()
        month_end = datetime.combine(next_month(month_of(view.now)), datetime.min.time())
        if self._day is None or view.now.hour == view.now.minute == 0:
            self._day = self._plan_month(view, month_end)
        until = min(view.now + WINDOW, month_end)
        # Keep to the slab of the month's plan. If that can't be done any more, pick again.
        for keep in (True, False) if self._day else (False,):
            try:
                action = self._plan_window(view, until, self._day, keep=keep)
            except NoPlan:
                continue
            self.released += self._day is not None and not keep
            return action
        self.failures += 1
        self.next = None
        return _store_sun(view)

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
            self._day = None
        self._month = month

    def _worth(self) -> Worth:
        """The worth of what is left at the month's end. Low on purpose for stored energy."""
        home, tariff = self.setting.home, self.setting.tariff
        lowest = rupees(lowest_price(tariff))
        units = lowest
        scheme = scheme_of(home, tariff)
        if self._had_surplus and isinstance(scheme, NetMetering):
            units = rupees(surplus_rate(home, scheme) or 0)
        return Worth(lowest * self.setting.battery.out_of / 1000, units)

    def _carried(self) -> Carried:
        return Carried(Lin(const=self.bank.wh / 1000), Lin(const=self.bank.paise / 100))

    def _now(self, view: View) -> tuple[Ahead, list[CarStay]]:
        now = Ahead(view.now, view.minutes, view.load_wh / 1000, view.solar_wh / 1000)
        if not view.car:
            return now, []
        steps = (view.car.leaves - view.now) // timedelta(minutes=view.minutes)
        return now, [CarStay(0, steps, view.car.need_wh / 1000)]

    def _ahead(self, view: View, until: datetime) -> tuple[list[Ahead], list[CarStay]]:
        now, plugged = self._now(view)
        later, stays = self.forecast.ahead(view, until)
        steps = [now, *later]
        busy = plugged[0].leave if plugged else 1
        shifted = [CarStay(max(s.arrive + 1, busy), s.leave + 1, s.need) for s in stays]
        kept = [cut_stay(s, len(steps)) for s in [*plugged, *shifted] if s.leave > s.arrive]
        return steps, [s for s in kept if s.leave > s.arrive]

    def _plan_month(self, view: View, month_end: datetime) -> _Day | None:
        steps, stays = self._ahead(view, month_end)
        month = month_of(view.now)
        worth, so_far = self._worth(), self._meter.so()
        stored = Lin(const=view.stored_wh / 1000)
        built = build(
            self.setting,
            steps,
            stays,
            stored,
            self._carried(),
            {month: so_far},
            worth,
            clear=MONTH_CLEAR,
        )
        try:
            found = built.problem.solve(nodes=self.nodes)
        except NoPlan:
            return None
        named = built.months[0].choices
        minutes = timedelta(minutes=view.minutes)
        plan = PeriodPlan(
            Proof(found.cost, found.bound, found.complete),
            steps[-1].start + minutes >= month_end,
            {name: found[on] > 0.5 for name, on in named},
        )
        self.period = plan
        self.unfinished += not found.complete
        built.problem.without_switches(found)
        priced = built.problem.solve(nodes=self.nodes)
        return _Day(
            plan,
            view.now,
            self._totals_after(steps, built.moves, priced),
            [-priced.prices[row] for row in built.moves.rows],
        )

    def _totals_after(self, steps: list[Ahead], moves: Moves, found: Solution) -> list[So]:
        meter = _Meter(self.setting.tariff)
        totals = [meter.so()]
        for i in reversed(range(len(steps))):
            bought, sold = found[moves.imported[i]], found[moves.exported[i]]
            meter.add(steps[i].start, steps[i].minutes, bought, sold, steps[i].solar)
            totals.append(meter.so())
        return totals[::-1]

    def _plan_window(self, view: View, until: datetime, day: _Day | None, *, keep: bool) -> Action:
        steps, stays = self._ahead(view, until)
        month = month_of(view.now)
        so_far, worth = self._meter.so(), self._worth()
        if day:
            rest = min((until - day.start) // timedelta(minutes=view.minutes), len(day.price))
            so_far += day.after[rest]
            if rest < len(day.price):
                worth = replace(worth, stored=day.price[rest - 1])
        stored = Lin(const=view.stored_wh / 1000)
        built = build(self.setting, steps, stays, stored, self._carried(), {month: so_far}, worth)
        if day and keep:
            for name, on in built.months[0].choices:
                built.problem.fix(on, float(day.plan.picked.get(name, False)))
        found = built.problem.solve(nodes=self.nodes)
        proof = Proof(found.cost, found.bound, found.complete)
        self.unfinished += not found.complete
        self.next = NextPlan(proof, day.plan if day and keep else None)
        return _first_action(view, built.moves, found)


def cut_stay(stay: CarStay, end: int) -> CarStay:
    """A stay that runs past the end needs only what can't wait until after it."""
    if stay.leave <= end:
        return stay
    after = (stay.leave - max(end, stay.arrive)) * CAR_W / 1000
    return CarStay(stay.arrive, max(end, stay.arrive), max(stay.need - after, 0.0))


def _first_action(view: View, moves: Moves, found: Solution) -> Action:
    moved = round((found[moves.charge[0]] - found[moves.discharge[0]]) * 1000)
    moved = max(-view.discharge_most_wh, min(moved, view.charge_most_wh))
    car = 0
    if view.car:
        wanted = round(found[moves.car[0]] * 1000)
        car = max(view.car.must_wh, min(wanted, view.car.most_wh))
    return Action(moved, car)


def _store_sun(view: View) -> Action:
    car = view.car.most_wh if view.car else 0
    net = view.load_wh + car - view.solar_wh
    return Action(max(-view.discharge_most_wh, min(-net, view.charge_most_wh)), car)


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
