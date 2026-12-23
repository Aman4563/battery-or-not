"""Work out a home's electricity bill from its meter readings. It never looks ahead or optimises.

Money is in whole paise and energy in whole Wh. Each line is rounded half up to a paisa.
"""

from calendar import monthrange
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from typing import Literal

from batteryornot.meter import Readings, day_bounds
from batteryornot.tariff import (
    Cite,
    FixedByPhase,
    FixedByUnits,
    NetBilling,
    NetMetering,
    SameZone,
    Scaled,
    Tariff,
)

Kind = Literal["energy", "per_unit", "fixed", "rent", "duty", "solar"]
WH_RATE = 100_000
"""Wh times a rate, divided by this, is paise."""
RATE = 100
"""A rate divided by this is paise."""


def rounded(top: int, bottom: int) -> int:
    """top / bottom to the nearest whole number. Halves go away from zero."""
    size = (2 * abs(top) + bottom) // (2 * bottom)
    return size if top >= 0 else -size


def ceil(top: int, bottom: int) -> int:
    return -(-top // bottom)


@dataclass(frozen=True)
class Home:
    phase: Literal["single_phase", "three_phase"]
    contract_w: int
    solar_w: int = 0
    scheme: str | None = None
    prepaid: bool = False
    urban: bool = False
    on_time_of_day: bool = False
    """Whether the supplier bills this home by time of day."""

    def __post_init__(self) -> None:
        if self.contract_w <= 0 or self.solar_w < 0:
            raise ValueError("loads and solar sizes must be positive")
        if bool(self.solar_w) != (self.scheme is not None):
            raise ValueError("a home with solar needs a scheme, and only a home with solar has one")


@dataclass(frozen=True)
class Bank:
    """What a solar home carries from one bill to the next."""

    wh: int = 0
    paise: int = 0


@dataclass(frozen=True)
class Line:
    kind: Kind
    label: str
    quantity: int
    unit: Literal["Wh", "month", "kW", "paise"]
    rate: int | None
    """In ten-thousandths of a rupee for each kWh, month or kW. None where there isn't one."""
    paise: int
    cite: tuple[Cite, ...]


@dataclass(frozen=True)
class Bill:
    month: date
    lines: tuple[Line, ...]
    billed_wh: int
    bank: Bank
    rule: Literal["in_force", "disputed", "unclear"]
    """The state of the solar rule used, or of the tariff for a home without solar."""
    missing: tuple[str, ...]

    @property
    def total(self) -> int:
        return sum(line.paise for line in self.lines)


@dataclass(frozen=True)
class YearBill:
    bills: tuple[Bill, ...]
    settlements: tuple[Line, ...]
    bank: Bank
    """What is left after the last month. It is not counted in the total."""

    @property
    def total(self) -> int:
        return sum(b.total for b in self.bills) + sum(line.paise for line in self.settlements)


def scheme_of(home: Home, tariff: Tariff) -> NetMetering | NetBilling | None:
    if home.scheme is None:
        return None
    for scheme in tariff.solar:
        if scheme.id == home.scheme:
            low, high = scheme.min_kw, scheme.max_kw
            if (low and home.solar_w < low * 1000) or (high and home.solar_w > high * 1000):
                raise ValueError(f"{scheme.id} does not allow a plant of {home.solar_w} W")
            return scheme
    raise ValueError(f"{tariff.id} has no solar scheme {home.scheme!r}")


def _energy(kind: Kind, label: str, wh: int, rate: int, cite: tuple[Cite, ...]) -> Line:
    return Line(kind, label, wh, "Wh", rate, rounded(wh * rate, WH_RATE), cite)


def _monthly(kind: Kind, label: str, rate: int, cite: tuple[Cite, ...]) -> Line:
    return Line(kind, label, 1, "month", rate, rounded(rate, RATE), cite)


def _cancel(
    need: dict[str, int], pool: int, order: Iterable[str], percent: dict[str, int]
) -> tuple[dict[str, int], int]:
    """Use banked units against imports, zone by zone. Percent is what one banked unit is worth."""
    left = dict(need)
    for zone in order:
        worth = pool * percent[zone] // 100
        if worth >= left[zone]:
            pool -= ceil(left[zone] * 100, percent[zone])
            left[zone] = 0
        else:
            left[zone] -= worth
            pool = 0
    return left, pool


def net(
    readings: Readings, home: Home, tariff: Tariff, scheme: NetMetering, bank: int
) -> tuple[dict[str, int], int]:
    """The units left to bill in each tariff zone, and the units banked."""
    rule = scheme.netting
    zones = rule.zones if isinstance(rule, Scaled) else tariff.zones
    into = {zone.id: 100 for zone in zones}
    out = dict(into)
    order: tuple[str, ...]
    if isinstance(rule, Scaled):
        order = rule.use_order
        if home.solar_w > rule.unscaled_up_to_kw * 1000:
            into, out = rule.into_bank, rule.out_of_bank
    elif isinstance(rule, SameZone):
        order = (rule.rest_counts_as,)
    else:
        order = rule.cancel_order
    imported = readings.by_zone(readings.imported, zones)
    exported = readings.by_zone(readings.exported, zones)
    need = {z: max(imported[z] - exported[z], 0) for z in imported}
    pool = bank + sum(max(exported[z] - imported[z], 0) * into[z] // 100 for z in imported)
    left, pool = _cancel(need, pool, order, out)
    if zones is tariff.zones:
        return left, pool
    # The solar rule has its own hours. Share what is left over the parts of the day in
    # proportion to use, so that time-of-day prices can still be applied.
    parts = [0] * len(readings.imported)
    for zone in zones:
        inside = [
            i
            for i, start in enumerate(readings.bounds[:-1])
            if any(p.start <= start < p.end for p in zone.periods)
        ]
        seen = 0
        for i in inside:
            before = seen
            seen += readings.imported[i]
            whole = imported[zone.id] or 1
            parts[i] = left[zone.id] * seen // whole - left[zone.id] * before // whole
    return readings.by_zone(tuple(parts), tariff.zones), pool


def _unit_lines(units: dict[str, int], home: Home, tariff: Tariff, *, allowed: bool) -> list[Line]:
    prices, change = tariff.units, tariff.time_of_day
    total = sum(units.values())
    limit = prices.each_slab[-1].up_to
    slabs: list[tuple[int, int, str]] = []
    if limit is not None and total > limit * 1000:
        slab = next(s for s in prices.whole_period if s.up_to is None or total <= s.up_to * 1000)
        slabs = [(total, slab.rate, "Units, one rate for all")]
    else:
        low = 0
        for slab in prices.each_slab:
            high = total if slab.up_to is None else min(total, slab.up_to * 1000)
            if high > low:
                slabs.append((high - low, slab.rate, f"Units above {low // 1000}"))
                low = high
    active = (
        change is not None
        and allowed
        and home.on_time_of_day
        and (change.phases == "any" or home.phase == "three_phase")
        and (change.above_units is None or total > change.above_units * 1000)
    )
    if change is None or not active or not slabs:
        return [_energy("energy", label, wh, rate, prices.cite) for wh, rate, label in slabs]
    cite = (*prices.cite, *change.cite)
    if change.kind == "per_unit":
        lines = [_energy("energy", label, wh, rate, prices.cite) for wh, rate, label in slabs]
        for zone, rate in change.per_unit.items():
            if rate and units[zone]:
                lines.append(
                    _energy("energy", f"Time-of-day change, {zone}", units[zone], rate, change.cite)
                )
        return lines
    if len(slabs) > 1:
        raise ValueError("a percentage by time of day needs a single rate for the month")
    lines = []
    for zone, percent in change.percent.items():
        if units[zone]:
            rate, rest = divmod(slabs[0][1] * percent, 100)
            if rest:
                raise ValueError("the time-of-day rate is not a whole number of rate units")
            label = f"Units, {zone.replace('_', ' ')}, {percent}% of the rate"
            lines.append(_energy("energy", label, units[zone], rate, cite))
    return lines


def _fixed_lines(total: int, readings: Readings, home: Home, tariff: Tariff) -> list[Line]:
    charge = tariff.fixed
    if isinstance(charge, FixedByUnits):
        row = next(r for r in charge.rows if r.up_to is None or total <= r.up_to * 1000)
        return [_monthly("fixed", "Fixed charge", getattr(row, home.phase), charge.cite)]
    if isinstance(charge, FixedByPhase):
        lines = [_monthly("fixed", "Fixed charge", getattr(charge, home.phase), charge.cite)]
        blocks = ceil(max(home.contract_w - 10_000, 0), 10_000)
        if blocks and home.phase == "three_phase":
            label = "Fixed charge for load above 10 kW"
            rate = charge.per_10_kw_above_10_kw * blocks
            lines.append(_monthly("fixed", label, rate, charge.cite))
        if home.urban:
            lines.append(_monthly("fixed", "Urban charge", charge.urban, charge.cite))
        return lines

    def demand(label: str, kw: int, rate: int) -> Line:
        return Line("fixed", label, kw, "kW", rate, rounded(kw * rate, RATE), charge.cite)

    contract, peak = home.contract_w, readings.peak_w
    if peak * 100 > contract * charge.excess_above_percent_of_contract:
        return [
            demand("Demand charge", ceil(contract, 1000), charge.per_kw),
            demand(
                "Demand above contract",
                ceil(peak - contract, 1000),
                charge.per_kw * charge.excess_multiplier,
            ),
        ]
    # In W times 100, so that the share of the contract stays exact.
    billed = max(peak * 100, contract * charge.least_percent_of_contract)
    return [demand("Demand charge", ceil(billed, 100_000), charge.per_kw)]


def bill(readings: Readings, home: Home, tariff: Tariff, bank: Bank | None = None) -> Bill:
    """The bill for one calendar month."""
    bank = bank or Bank()
    days = monthrange(readings.month.year, readings.month.month)[1]
    last = readings.month.replace(day=days)
    if not (tariff.applies_on(readings.month) and tariff.applies_on(last)):
        raise ValueError(f"{tariff.id} does not cover {readings.month:%B %Y}")
    if readings.bounds != day_bounds(tariff):
        raise ValueError("these readings were taken for another tariff")
    scheme = scheme_of(home, tariff)
    if scheme is None and (any(readings.exported) or bank != Bank()):
        raise ValueError("a home without a solar scheme can't export or bank units")

    banked = bank.wh
    if isinstance(scheme, NetMetering):
        units, banked = net(readings, home, tariff, scheme, bank.wh)
    else:
        units = readings.by_zone(readings.imported, tariff.zones)
    total = sum(units.values())

    allowed = not isinstance(scheme, NetMetering) or scheme.time_of_day
    lines = _unit_lines(units, home, tariff, allowed=allowed)
    lines += [
        _energy("per_unit", item.label, total, item.rate, item.cite)
        for item in tariff.per_unit
        if total and (item.only == "everyone" or home.prepaid)
    ]
    lines += _fixed_lines(total, readings, home, tariff)
    lines += [
        _monthly("rent", rent.label, getattr(rent, home.phase), rent.cite)
        for rent in tariff.meter_rent
        if rent.only == "everyone" or scheme
    ]
    if tariff.duty:
        on = {"energy"} if tariff.duty.on == "energy" else {"energy", "per_unit", "fixed"}
        base = sum(line.paise for line in lines if line.kind in on)
        if base:
            label = f"Electricity duty, {tariff.duty.percent}%"
            amount = rounded(base * tariff.duty.percent, 100)
            lines.append(Line("duty", label, base, "paise", None, amount, tariff.duty.cite))

    credit = bank.paise
    if isinstance(scheme, NetBilling):
        lines += _export_lines(readings, scheme)
    elif isinstance(scheme, NetMetering) and isinstance(scheme.netting, Scaled):
        line, banked = _use_surplus(sum(line.paise for line in lines), banked, scheme)
        banked -= rounded(banked * scheme.netting.monthly_charge_percent, 100)
        lines += [line] if line else []
    due = sum(line.paise for line in lines)
    used = min(credit, max(due, 0))
    if used and scheme:
        label = "Credit from earlier bills"
        lines.append(Line("solar", label, used, "paise", None, -used, scheme.cite))
        credit, due = credit - used, due - used
    if due < 0 and scheme:
        label = "Credit moved to the next bill"
        lines.append(Line("solar", label, -due, "paise", None, -due, scheme.cite))
        credit -= due
    return Bill(
        month=readings.month,
        lines=tuple(lines),
        billed_wh=total,
        bank=Bank(banked, credit),
        rule=scheme.status.state if scheme else tariff.status.state,
        missing=tuple(gap.item for gap in tariff.missing),
    )


def _export_lines(readings: Readings, scheme: NetBilling) -> list[Line]:
    peak = 0
    if scheme.peak:
        peak = sum(
            amount
            for start, amount in zip(readings.bounds, readings.exported, strict=False)
            if scheme.peak.start <= start < scheme.peak.end
        )
    lines = []
    if rest := sum(readings.exported) - peak:
        lines.append(_energy("solar", "Units exported", rest, -scheme.export_rate, scheme.cite))
    if scheme.peak and peak:
        rate = rounded(scheme.export_rate * scheme.peak.percent, 100)
        label = "Units exported at peak hours"
        lines.append(_energy("solar", label, peak, -rate, scheme.peak.cite))
    return lines


def _use_surplus(charges: int, banked: int, scheme: NetMetering) -> tuple[Line | None, int]:
    """Surplus units pay the month's charges, at the rate for unused units."""
    rate = scheme.year_end.rate
    if not banked or not rate:
        return None, banked
    used = min(banked, ceil(charges * WH_RATE, rate))
    value = min(charges, rounded(used * rate, WH_RATE))
    label = "Surplus units used to pay the charges"
    return Line("solar", label, used, "Wh", -rate, -value, scheme.cite), banked - used


def settle(bank: Bank, home: Home, tariff: Tariff) -> tuple[Line, ...]:
    """What happens on 31 March to units and credit that were not used."""
    scheme = scheme_of(home, tariff)
    lines = []
    if isinstance(scheme, NetMetering) and bank.wh:
        end = scheme.year_end
        if end.rate is not None:
            line = _energy("solar", "Unused units, paid", bank.wh, -end.rate, end.cite)
        else:
            why = "lapsed" if end.kind == "lapses" else "rate not found, so not counted"
            line = Line("solar", f"Unused units, {why}", bank.wh, "Wh", None, 0, end.cite)
        lines.append(line)
    if scheme and bank.paise:
        label = "Unused credit, paid"
        lines.append(Line("solar", label, bank.paise, "paise", None, -bank.paise, scheme.cite))
    return tuple(lines)


def year(months: Iterable[Readings], home: Home, tariff: Tariff) -> YearBill:
    """Consecutive months in order. The bank is settled after each March."""
    bank, bills, settlements = Bank(), list[Bill](), list[Line]()
    for readings in months:
        if bills:
            after = bills[-1].month
            due = next_month(after)
            if readings.month != due:
                raise ValueError(f"expected {due:%B %Y}, found {readings.month:%B %Y}")
        bills.append(bill(readings, home, tariff, bank))
        bank = bills[-1].bank
        if readings.month.month == 3:
            settlements += settle(bank, home, tariff)
            bank = Bank()
    return YearBill(tuple(bills), tuple(settlements), bank)


def next_month(month: date) -> date:
    """The first day of the next month."""
    if month.month == 12:
        return date(month.year + 1, 1, 1)
    return month.replace(month=month.month + 1)
