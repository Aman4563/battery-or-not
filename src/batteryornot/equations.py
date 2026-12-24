"""The bill of one month as equations, so that a solver can plan against it.

The equations follow `bill.py` rule by rule. They leave out only its rounding to whole paise and
watt-hours. Tests compare the two on random homes. Energy is in kWh and money in rupees.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from itertools import pairwise

from batteryornot.bill import (
    Choices,
    Home,
    by_price,
    ceil,
    check_time_of_day,
    grid_support_rule,
    scheme_of,
    surplus_rate,
)
from batteryornot.meter import day_bounds
from batteryornot.solver import Lin, Problem, total
from batteryornot.tariff import (
    SCALE,
    FixedByPhase,
    FixedByUnits,
    NetBilling,
    NetMetering,
    SameZone,
    Scaled,
    Tariff,
    Zone,
)

ZERO = Lin()
CLEAR = 0.02
"""How far a plan stays below a limit where the whole bill jumps, in kWh and in kW.

A plan that aims at the limit itself goes over it by a watt-hour of rounding.
"""


@dataclass(frozen=True)
class Flows:
    """What passes the meter in one month, by part of the day as in `day_bounds`."""

    imported: tuple[Lin, ...]
    exported: tuple[Lin, ...]
    generated: Lin
    peak_kw: Lin
    """At least the highest average draw over one step."""


@dataclass(frozen=True)
class Carried:
    """What a solar home takes from one bill to the next."""

    units: Lin = ZERO
    credit: Lin = ZERO


@dataclass(frozen=True)
class MonthCost:
    month: date
    paid: Lin
    """The bill, after credit, and anything paid out on 31 March."""
    carried: Carried
    units: Lin
    """The units billed."""
    choices: tuple[tuple[str, Lin], ...]
    """The switches that pick a slab or a row of the fixed charge, with a name for each."""


def rupees(rate: int) -> float:
    return rate / SCALE


def _positive(problem: Problem, what: Lin) -> tuple[Lin, Lin]:
    """What, split into the part above zero and the part below it. One of the two is zero."""
    most, least = problem.most(what), problem.least(what)
    above, below = problem.column(max(most, 0.0)), problem.column(max(-least, 0.0))
    problem.equal(above - below, what)
    if most > 0 and least < 0:
        side = problem.switch()
        problem.zero_unless(above, side)
        problem.zero_unless(below, 1 + side * -1)
    return above, below


def _in_order(
    problem: Problem, need: Sequence[Lin], worth: Sequence[float], pool: Lin
) -> list[Lin]:
    """Use a pool against needs, one after the other. Returns what is left of each, then the pool.

    A unit of the pool covers `worth` units of a need.
    """
    size = max(problem.most(pool), 0.0)
    taken = [problem.column(size) for _ in need]
    left = [problem.column(max(problem.most(n), 0.0)) for n in need]
    rest = problem.column(size)
    problem.equal(total([*taken, rest]), pool)
    for i, (amount, value) in enumerate(zip(need, worth, strict=True)):
        problem.equal(left[i] + taken[i] * value, amount)
        later = total([*taken[i + 1 :], rest])
        if problem.most(left[i]) > 0 and size > 0:
            met = problem.switch()
            problem.zero_unless(later, met)
            problem.zero_unless(left[i], 1 + met * -1)
    return [*left, rest]


def _sum_zone(amounts: Sequence[Lin], bounds: Sequence[int], *zones: Zone) -> Lin:
    """The amounts that fall in every one of the zones."""
    return total(
        [
            amount
            for start, amount in zip(bounds, amounts, strict=False)
            if all(any(p.start <= start < p.end for p in zone.periods) for zone in zones)
        ]
    )


@dataclass(frozen=True)
class _Netted:
    units: dict[str, Lin]
    """Units left to bill in each tariff zone, or all of them under "all"."""
    rest: Lin
    later: Lin
    """Units cancelled outside the solar hours, for a grid support charge."""


def _net(
    problem: Problem,
    flows: Flows,
    home: Home,
    tariff: Tariff,
    scheme: NetMetering,
    choices: Choices,
    pool: Lin,
    *,
    by_time: bool,
) -> _Netted:
    bounds, rule = day_bounds(tariff), scheme.netting
    exported = list(flows.exported)
    support = grid_support_rule(home, scheme)
    until_then = support.until_then if support and not home.earlier_solar else None
    left_after = 1.0
    if until_then and choices.grid_support == "not_yet":
        left_after = 1 - until_then.percent_of_exports / 100
    if choices.kept_from == "all_exports":
        exported = [e * left_after for e in exported]
        left_after = 1.0

    if not by_time and not isinstance(rule, Scaled | SameZone):
        # Every unit cancels every other, so the hours don't matter.
        due = total(list(flows.imported)) - total(exported)
        if left_after < 1:
            due, extra = _positive(problem, due)
            due -= extra * left_after
        billed, rest = _positive(problem, due - pool)
        return _Netted({"all": billed}, rest, ZERO)

    zones = rule.zones if isinstance(rule, Scaled) else tariff.zones
    into = {zone.id: 100 for zone in zones}
    out = dict(into)
    order = by_price(tariff, choices)
    if isinstance(rule, Scaled):
        order = rule.use_order
        if home.solar_w > rule.unscaled_up_to_kw * 1000:
            into, out = rule.into_bank, rule.out_of_bank
    elif isinstance(rule, SameZone):
        order = (rule.rest_counts_as,)
    need, spare = {}, []
    for zone in zones:
        flow = _sum_zone(flows.imported, bounds, zone) - _sum_zone(exported, bounds, zone)
        need[zone.id], extra = _positive(problem, flow)
        spare.append(extra * (left_after * into[zone.id] / 100))
    *left, rest = _in_order(
        problem, [need[z] for z in order], [out[z] / 100 for z in order], total([pool, *spare])
    )
    units = need | dict(zip(order, left, strict=True))
    later = total([need[z] - units[z] for z in units if z != "solar"])
    if not isinstance(rule, Scaled):
        return _Netted(units, rest, later)
    if not by_time:
        return _Netted({"all": total(list(units.values()))}, rest, later)

    # What was cancelled in each part of the day comes off its tariff zones in order of price.
    by_zone: dict[str, list[Lin]] = {zone.id: [] for zone in tariff.zones}
    known = {zone.id: zone for zone in tariff.zones}
    for zone in zones:
        drawn = [
            _sum_zone(flows.imported, bounds, zone, known[z]) for z in by_price(tariff, choices)
        ]
        gone = _sum_zone(flows.imported, bounds, zone) - units[zone.id]
        *kept, nothing = _in_order(problem, drawn, [1.0] * len(drawn), _held(problem, gone))
        problem.equal(nothing, 0.0)
        for name, amount in zip(by_price(tariff, choices), kept, strict=True):
            by_zone[name].append(amount)
    return _Netted({name: total(parts) for name, parts in by_zone.items()}, rest, later)


def _held(problem: Problem, what: Lin) -> Lin:
    """The same amount as one column, which is known not to be below zero."""
    column = problem.column(max(problem.most(what), 0.0))
    problem.equal(column, what)
    return column


def _pieces(problem: Problem, units: Lin, slabs: Sequence[tuple[int | None, int]]) -> Lin:
    """The cost of units where each slab prices only its own units."""
    rates = [rate for _, rate in slabs]
    if rates != sorted(rates):
        raise ValueError("slabs that get cheaper are not supported")
    most = max(problem.most(units), 0.0)
    parts, cost, low = [], [], 0
    for up_to, rate in slabs:
        part = problem.column(most if up_to is None else min(up_to - low, most))
        parts.append(part)
        cost.append(part * rupees(rate))
        low = up_to or low
    problem.equal(total(parts), units)
    return total(cost)


def _energy(
    problem: Problem, units: dict[str, Lin], tariff: Tariff, *, by_time: bool, clear: float
) -> tuple[Lin, list[tuple[str, Lin]]]:
    prices = tariff.units
    change = tariff.time_of_day if by_time else None
    limit = prices.each_slab[-1].up_to
    own_units = [(slab.up_to, slab.rate) for slab in prices.each_slab]
    everything = total(list(units.values()))
    extra = ZERO
    percent: dict[str, int] = {}
    if change and change.kind == "per_unit":
        if change.above_units is not None:
            raise ValueError("this mix of time-of-day rules is not supported")
        extra = total([units[z] * rupees(rate) for z, rate in change.per_unit.items() if rate])
    elif change:
        percent = change.percent
    if limit is None:
        if not percent:
            return _pieces(problem, everything, own_units) + extra, []
        if len(own_units) > 1 or (change and change.above_units is not None):
            raise ValueError("this mix of time-of-day rules is not supported")
        rate = rupees(own_units[0][1])
        return total([units[z] * (rate * share / 100) for z, share in percent.items()]), []

    # One rate for all units above the limit: a switch for each slab, and only one is on.
    if percent and (change is None or change.above_units != limit):
        raise ValueError("this mix of time-of-day rules is not supported")
    names, switches, cost = [], [], []
    shares: dict[str, list[Lin]] = {zone: [] for zone in units}
    limits = [limit, *(slab.up_to for slab in prices.whole_period)]
    rates = [None, *(slab.rate for slab in prices.whole_period)]
    most = max(problem.most(everything), 0.0)
    for (low, high), flat in zip(pairwise([0, *limits]), rates, strict=True):
        begin = low - clear if low else 0.0
        if begin > most:
            continue
        on = problem.switch()
        top = most if high is None else min(high - clear, most)
        here = {zone: problem.column(top) for zone in units}
        for zone, amount in here.items():
            shares[zone].append(amount)
        amount = total(list(here.values()))
        problem.at_most(amount, on * top)
        problem.at_most(on * begin, amount)
        if flat is None:
            cost.append(_pieces(problem, amount, own_units))
        else:
            cost += [here[z] * (rupees(flat) * percent.get(z, 100) / 100) for z in units]
        switches.append(on)
        names.append((f"units up to {high}" if high else f"units above {low}", on))
    problem.equal(total(switches), 1.0)
    for zone, amount in units.items():
        problem.equal(total(shares[zone]), amount)
    return total(cost) + extra, names


def _fixed(
    problem: Problem, billed: Lin, flows: Flows, home: Home, tariff: Tariff, clear: float
) -> tuple[Lin, list[tuple[str, Lin]]]:
    charge = tariff.fixed
    if isinstance(charge, FixedByUnits):
        amount = billed
        if home.scheme and charge.solar:
            if home.fixed_per_kw:
                return ZERO + ceil(home.contract_w, 1000) * rupees(charge.solar.or_per_kw), []
            amount = total(list(flows.imported)) + flows.generated - total(list(flows.exported))
        most = max(problem.most(amount), 0.0)
        low, cost, names = 0, [], []
        lowest, highest = [], []
        for row in charge.rows:
            begin = low - clear if low else 0.0
            if begin > most:
                break
            on = problem.switch()
            cost.append(on * rupees(getattr(row, home.phase)))
            lowest.append(on * begin)
            highest.append(on * (most if row.up_to is None else min(row.up_to - clear, most)))
            name = f"fixed charge up to {row.up_to}" if row.up_to else f"fixed charge above {low}"
            names.append((name, on))
            low = row.up_to or low
        problem.equal(total([on for _, on in names]), 1.0)
        problem.at_most(amount, total(highest))
        problem.at_most(total(lowest), amount)
        return total(cost), names
    if isinstance(charge, FixedByPhase):
        rate = getattr(charge, home.phase)
        if home.phase == "three_phase":
            rate += charge.per_10_kw_above_10_kw * ceil(max(home.contract_w - 10_000, 0), 10_000)
        return ZERO + rupees(rate + (charge.urban if home.urban else 0)), []

    contract = home.contract_w / 1000
    whole = ceil(home.contract_w, 1000)
    limit = contract * charge.excess_above_percent_of_contract / 100
    floor = ceil(home.contract_w * charge.least_percent_of_contract, 100_000)
    peak = flows.peak_kw + clear
    most = max(problem.most(peak), 0.0)
    kw = problem.column(max(whole, floor, ceil(round(limit * 1000), 1000)), floor, whole=True)
    if most <= limit:
        problem.at_most(peak, kw)
        return kw * rupees(charge.per_kw), []
    over = problem.switch()
    excess = problem.column(int(most - contract) + 1, whole=True)
    problem.at_most(peak, kw + over * most)
    problem.at_most(peak, limit + over * (most - limit))
    problem.at_most(over * whole, kw)
    problem.at_most(peak - contract, excess + (1 + over * -1) * (limit - contract))
    rate = rupees(charge.per_kw)
    demand = kw * rate + excess * (rate * charge.excess_multiplier)
    return demand, [("demand above the contract", over)]


def month_cost(
    problem: Problem,
    flows: Flows,
    home: Home,
    tariff: Tariff,
    month: date,
    choices: Choices,
    before: Carried,
    *,
    clear: float = 0.0,
) -> MonthCost:
    """Add the equations for one month's bill, and the settlement if the month is March.

    With `clear`, being that close below a limit where the whole bill jumps counts as over it.
    """
    check_time_of_day(home, tariff)
    scheme = scheme_of(home, tariff, month)
    change = tariff.time_of_day
    by_time = bool(
        change
        and home.on_time_of_day
        and (change.phases == "any" or home.phase == "three_phase")
        and (not isinstance(scheme, NetMetering) or scheme.time_of_day)
    )
    rest = later = ZERO
    if isinstance(scheme, NetMetering):
        netted = _net(problem, flows, home, tariff, scheme, choices, before.units, by_time=by_time)
        units, rest, later = netted.units, netted.rest, netted.later
    elif by_time:
        bounds = day_bounds(tariff)
        units = {z.id: _sum_zone(flows.imported, bounds, z) for z in tariff.zones}
    else:
        units = {"all": total(list(flows.imported))}
    billed = total(list(units.values()))

    energy, slabs = _energy(problem, units, tariff, by_time=by_time, clear=clear)
    per_unit = total(
        [
            billed * rupees(item.rate)
            for item in tariff.per_unit
            if item.only == "everyone" or home.prepaid
        ]
    )
    fixed, rows = _fixed(problem, billed, flows, home, tariff, clear)
    rent = sum(
        rupees(getattr(r, home.phase))
        for r in tariff.meter_rent
        if r.only == "everyone" or home.scheme
    )
    charges = energy + per_unit + fixed + rent
    if tariff.duty:
        share = tariff.duty.percent / 100
        taxed = energy if tariff.duty.on == "energy" else energy + per_unit + fixed
        charges += taxed * share
    if isinstance(scheme, NetMetering):
        support = grid_support_rule(home, scheme)
        if support and (support.condition is None or choices.grid_support == "billed"):
            used = flows.generated if support.units == "all_units_made" else later
            charges += _pieces(problem, used, [(slab.up_to, slab.rate) for slab in support.rates])

    after = Carried()
    paid = charges
    if isinstance(scheme, NetBilling):
        paid, after = _credit(problem, charges - _export_pay(flows, tariff, scheme), before.credit)
    elif isinstance(scheme, NetMetering):
        worth = surplus_rate(home, scheme)
        if isinstance(scheme.netting, Scaled):
            if scheme.netting.surplus_pays_charges and worth:
                paid, rest = _pay_with_surplus(problem, charges, rest, rupees(worth))
            if month.month != 3 or choices.march_charge == "taken":
                rest *= 1 - scheme.netting.monthly_charge_percent / 100
        after = Carried(units=rest)
    if month.month == 3 and scheme:
        end = 0
        if isinstance(scheme, NetMetering):
            end = surplus_rate(home, scheme) or 0
            if scheme.year_end.last and choices.unknown_year_end == "last_known":
                end = scheme.year_end.last.rate
        paid = paid - after.units * rupees(end) - after.credit
        after = Carried()
    return MonthCost(month, paid, after, billed, (*slabs, *rows))


def _export_pay(flows: Flows, tariff: Tariff, scheme: NetBilling) -> Lin:
    parts = []
    for start, amount in zip(day_bounds(tariff), flows.exported, strict=False):
        rate = rupees(scheme.export_rate)
        if scheme.peak and scheme.peak.start <= start < scheme.peak.end:
            rate *= scheme.peak.percent / 100
        parts.append(amount * rate)
    return total(parts)


def _credit(problem: Problem, due: Lin, credit: Lin) -> tuple[Lin, Carried]:
    paid, left = _positive(problem, due - credit)
    return paid, Carried(credit=left)


def _pay_with_surplus(problem: Problem, charges: Lin, units: Lin, rate: float) -> tuple[Lin, Lin]:
    """Surplus units pay the charges first. Returns what is still due, and the units left."""
    due, spare = _positive(problem, charges - units * rate)
    return due, spare * (1 / rate)
