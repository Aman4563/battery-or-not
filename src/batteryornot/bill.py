"""Work out a home's electricity bill from its meter readings. It never looks ahead or optimises.

Money is in whole paise and energy in whole Wh. Each line is rounded half up to a paisa.
"""

from calendar import monthrange
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date
from itertools import product
from typing import Literal

from batteryornot.meter import Readings, day_bounds
from batteryornot.tariff import (
    Cite,
    FixedByDemand,
    FixedByPhase,
    FixedByUnits,
    GridSupport,
    Missing,
    NetBilling,
    NetMetering,
    SameZone,
    Scaled,
    Tariff,
)

Kind = Literal["energy", "per_unit", "fixed", "rent", "duty", "grid_support", "solar"]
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
    fixed_per_kw: bool = False
    """Whether a home with solar chose the fixed charge on its connected load, where it can."""
    earlier_solar: bool = False
    """Whether its plant is from before the day its scheme treats plants as new: 5 November
    2025 for Kerala's 2025 rules, and 30 March 2020 in Maharashtra.
    """

    def __post_init__(self) -> None:
        if self.contract_w <= 0 or self.solar_w < 0:
            raise ValueError("loads and solar sizes must be positive")
        if bool(self.solar_w) != (self.scheme is not None):
            raise ValueError("a home with solar needs a scheme, and only a home with solar has one")


@dataclass(frozen=True)
class Choices:
    """Which way to read the rules where the documents leave it open.

    No set of choices is the cautious one: which is worse for a battery depends on the home. An
    answer has to hold for every set that `ways` lists. The defaults are for showing one bill.
    """

    cancel_first: Literal["dear", "cheap"] = "dear"
    """Which hours solar units cancel first, where a rule doesn't say."""
    unknown_year_end: Literal["last_known", "nothing"] = "last_known"
    """What unused units earn on 31 March, where this year's rate wasn't found."""
    grid_support: Literal["billed", "not_yet"] = "billed"
    """Whether a grid support charge that waits on a condition has started."""
    march_charge: Literal["not_taken", "taken"] = "not_taken"
    """Whether the monthly charge on banked units is taken in March, before the year-end payment."""
    kept_from: Literal["all_exports", "after_netting"] = "all_exports"
    """Whether the share of exports that the supplier keeps comes off every unit sent out, or only
    off what is left after setting exports against use in the same hours.
    """

    def __str__(self) -> str:
        return (
            f"solar units cancel {self.cancel_first} hours first; "
            f"unknown year-end rate: {self.unknown_year_end.replace('_', ' ')}; "
            f"grid support charge: {self.grid_support.replace('_', ' ')}; "
            f"banking charge in March: {self.march_charge.replace('_', ' ')}; "
            f"units kept from: {self.kept_from.replace('_', ' ')}"
        )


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
    choices: Choices
    """The reading that this bill uses. Other readings can give another bill."""
    missing: tuple[Missing, ...]
    """What the tariff file leaves out, and whether it could change an answer for this home."""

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


def check_time_of_day(home: Home, tariff: Tariff) -> None:
    change = tariff.time_of_day
    if change and change.required and not home.on_time_of_day:
        raise ValueError(f"{tariff.id} bills every home by time of day")


def scheme_of(
    home: Home, tariff: Tariff, month: date | None = None
) -> NetMetering | NetBilling | None:
    """The home's solar scheme. It is an error if the scheme isn't for this home or month."""
    if home.scheme is None:
        return None
    scheme = next((s for s in tariff.solar if s.id == home.scheme), None)
    if scheme is None:
        raise ValueError(f"{tariff.id} has no solar scheme {home.scheme!r}")
    if why := _outside(home, scheme, month):
        raise ValueError(f"{scheme.id} {why}")
    return scheme


def _outside(home: Home, scheme: NetMetering | NetBilling, month: date | None) -> str | None:
    rule, plant, load = scheme.limits, home.solar_w, home.contract_w
    stays = home.earlier_solar and rule.earlier_plants_stay
    if month and month < rule.starts:
        return f"starts on {rule.starts}"
    if rule.min_kw and plant < rule.min_kw * 1000:
        return f"needs a plant of at least {rule.min_kw} kW"
    if rule.max_kw and not stays and plant > rule.max_kw * 1000:
        return f"allows a plant of up to {rule.max_kw} kW"
    most = rule.max_kw_single_phase
    if most and home.phase == "single_phase" and plant > most * 1000:
        return f"allows a plant of up to {most} kW on a single-phase supply"
    if rule.within_load and not stays and plant > load:
        return "does not allow a plant larger than the home's load"
    if rule.max_load_kw and load > rule.max_load_kw * 1000:
        return f"is for homes with a load of up to {rule.max_load_kw} kW"
    return None


def ways(home: Home, tariff: Tariff, month: date) -> tuple[tuple[Home, Choices], ...]:
    """Every reading of the unsettled rules that could give this home a different bill.

    An answer has to hold for all of them, or it depends on the reading. Where two sets of rules are
    in dispute, a home that one of them has no place for is refused, since the answer can't be
    checked under both. Net billing is a scheme that a home chooses, so it is never added as a
    reading of net metering, or the other way round.
    """
    check_time_of_day(home, tariff)
    own = scheme_of(home, tariff, month)
    if own is None:
        return ((home, Choices()),)
    schemes = [own]
    if own.status.state != "in_force" and isinstance(own, NetMetering):
        for other in tariff.solar:
            if not isinstance(other, NetMetering) or other == own or month < other.limits.starts:
                continue
            if why := _outside(home, other, month):
                raise ValueError(
                    f"can't check this home under every set of rules: {other.id} {why}"
                )
            schemes.append(other)
    found = []
    for scheme in schemes:
        order: tuple[Literal["dear", "cheap"], ...] = ("dear",)
        end: tuple[Literal["last_known", "nothing"], ...] = ("last_known",)
        support: tuple[Literal["billed", "not_yet"], ...] = ("billed",)
        march: tuple[Literal["not_taken", "taken"], ...] = ("not_taken",)
        if isinstance(scheme, NetMetering):
            if home.on_time_of_day and scheme.time_of_day and scheme.netting.kind != "same_zone":
                order = ("dear", "cheap")
            if scheme.year_end.kind == "unknown":
                end = ("last_known", "nothing")
            if (rule := grid_support_rule(home, scheme)) and rule.condition:
                support = ("billed", "not_yet")
            if isinstance(scheme.netting, Scaled) and scheme.netting.monthly_charge_percent:
                march = ("not_taken", "taken")
        for choice in product(order, end, support, march):
            choices = Choices(*choice)
            found.append((replace(home, scheme=scheme.id), choices))
            if choices.grid_support == "not_yet" and not home.earlier_solar:
                after = replace(choices, kept_from="after_netting")
                found.append((replace(home, scheme=scheme.id), after))
    return tuple(found)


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


def by_price(tariff: Tariff, choices: Choices) -> tuple[str, ...]:
    """The parts of the day in the order that solar units cancel them, by their price."""
    change = tariff.time_of_day
    prices = {zone.id: 0 for zone in tariff.zones}
    if change:
        prices |= change.percent if change.kind == "percent" else change.per_unit
    sign = -1 if choices.cancel_first == "dear" else 1
    return tuple(sorted(prices, key=lambda zone: sign * prices[zone]))


@dataclass(frozen=True)
class Netted:
    units: dict[str, int]
    """Left to bill, in each tariff zone."""
    bank: int
    used_later: int
    """Cancelled by banked or left-over units outside the solar hours."""
    kept: int
    """Kept by the supplier out of what the home sent to the grid."""


def net(
    readings: Readings, home: Home, tariff: Tariff, scheme: NetMetering, bank: int, choices: Choices
) -> Netted:
    """Set exports, and units from earlier bills, against imports."""
    rule = scheme.netting
    ranked = by_price(tariff, choices)
    zones = rule.zones if isinstance(rule, Scaled) else tariff.zones
    into = {zone.id: 100 for zone in zones}
    out = dict(into)
    if isinstance(rule, Scaled):
        order = rule.use_order
        if home.solar_w > rule.unscaled_up_to_kw * 1000:
            into, out = rule.into_bank, rule.out_of_bank
    elif isinstance(rule, SameZone):
        order = (rule.rest_counts_as,)
    else:
        order = ranked
    exported_parts = readings.exported
    support = grid_support_rule(home, scheme)
    until_then = support.until_then if support and not home.earlier_solar else None
    percent = 0
    if until_then and choices.grid_support == "not_yet":
        percent = until_then.percent_of_exports
    if choices.kept_from == "all_exports":
        exported_parts = tuple(wh - rounded(wh * percent, 100) for wh in exported_parts)
    kept = sum(readings.exported) - sum(exported_parts)
    imported = readings.by_zone(readings.imported, zones)
    exported = readings.by_zone(exported_parts, zones)
    need = {z: max(imported[z] - exported[z], 0) for z in imported}
    spare = {z: max(exported[z] - imported[z], 0) for z in imported}
    if choices.kept_from == "after_netting":
        # Without time-of-day prices the whole month is one block of hours.
        left_over = list(spare.values())
        if not home.on_time_of_day:
            left_over = [max(sum(exported.values()) - sum(imported.values()), 0)]
        kept = sum(rounded(wh * percent, 100) for wh in left_over)
    pool = bank + sum(wh * into[z] // 100 for z, wh in spare.items())
    if choices.kept_from == "after_netting":
        pool -= kept
    left, pool = _cancel(need, pool, order, out)
    used_later = sum(need[z] - left[z] for z in need if z != "solar")
    if not isinstance(rule, Scaled):
        return Netted(left, pool, used_later, kept)
    # The solar rule has its own hours. Take what was cancelled in each of them from the parts of
    # the day in order of price, so that time-of-day prices can still be applied.
    units = dict.fromkeys(ranked, 0)
    for zone in zones:
        inside = tuple(
            wh if any(p.start <= start < p.end for p in zone.periods) else 0
            for start, wh in zip(readings.bounds, readings.imported, strict=False)
        )
        gone = imported[zone.id] - left[zone.id]
        drawn = readings.by_zone(inside, tariff.zones)
        for part in ranked:
            taken = min(gone, drawn[part])
            units[part] += drawn[part] - taken
            gone -= taken
    return Netted(units, pool, used_later, kept)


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


def above_contract(peak_w: int, contract_w: int, charge: FixedByDemand) -> bool:
    """Whether a month with this draw pays the higher rate for demand above the contract."""
    return peak_w * 100 > contract_w * charge.excess_above_percent_of_contract


def fitting_contract(peak_w: int, charge: FixedByDemand) -> int:
    """The smallest contract in whole kW that this draw is not above, in W."""
    return ceil(peak_w * 100, 1000 * charge.excess_above_percent_of_contract) * 1000


def _fixed_lines(total: int, readings: Readings, home: Home, tariff: Tariff) -> list[Line]:
    charge = tariff.fixed
    if isinstance(charge, FixedByUnits):
        cite = charge.cite
        if home.scheme and charge.solar:
            cite = charge.solar.cite
            if home.fixed_per_kw:
                kw, rate = ceil(home.contract_w, 1000), charge.solar.or_per_kw
                amount = rounded(kw * rate, RATE)
                return [Line("fixed", "Fixed charge on load", kw, "kW", rate, amount, cite)]
            total = readings.used
        row = next(r for r in charge.rows if r.up_to is None or total <= r.up_to * 1000)
        return [_monthly("fixed", "Fixed charge", getattr(row, home.phase), cite)]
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
    if above_contract(peak, contract, charge):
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


def grid_support_rule(home: Home, scheme: NetMetering) -> GridSupport | None:
    rule = scheme.grid_support
    if rule is None:
        return None
    size = home.solar_w if rule.size_of == "plant" else home.contract_w
    return rule if size > rule.above_kw * 1000 else None


def _grid_support_lines(units: int, rule: GridSupport) -> list[Line]:
    lines, low = [], 0
    for slab in rule.rates:
        high = units if slab.up_to is None else min(units, slab.up_to * 1000)
        if high > low:
            label = f"Grid support charge, units above {low // 1000}"
            lines.append(_energy("grid_support", label, high - low, slab.rate, rule.cite))
            low = high
    return lines


def _missing(
    home: Home, tariff: Tariff, scheme: NetMetering | NetBilling | None
) -> tuple[Missing, ...]:
    """The gaps in the tariff file that touch this home."""
    net_metering = scheme if isinstance(scheme, NetMetering) else None
    skip = set()
    if net_metering is None or net_metering.year_end.kind != "unknown":
        skip.add("year_end")
    if net_metering is None or grid_support_rule(home, net_metering) is None:
        skip.add("grid_support")
    return tuple(gap for gap in tariff.missing if gap.about not in skip and gap_applies(gap, home))


def gap_applies(gap: Missing, home: Home) -> bool:
    """Whether the home is one that the text of the item is about."""
    if gap.only == "homes_without_solar" and home.scheme:
        return False
    return home.contract_w > (gap.above_load_kw or 0) * 1000


def bill(
    readings: Readings,
    home: Home,
    tariff: Tariff,
    bank: Bank | None = None,
    choices: Choices | None = None,
) -> Bill:
    """The bill for one calendar month."""
    bank, choices = bank or Bank(), choices or Choices()
    days = monthrange(readings.month.year, readings.month.month)[1]
    last = readings.month.replace(day=days)
    if not (tariff.applies_on(readings.month) and tariff.applies_on(last)):
        raise ValueError(f"{tariff.id} does not cover {readings.month:%B %Y}")
    if readings.bounds != day_bounds(tariff):
        raise ValueError("these readings were taken for another tariff")
    check_time_of_day(home, tariff)
    scheme = scheme_of(home, tariff, readings.month)
    if scheme is None and (any(readings.exported) or bank != Bank()):
        raise ValueError("a home without a solar scheme can't export or bank units")
    if isinstance(scheme, NetBilling) and bank.wh:
        raise ValueError("a home on net billing banks money, not units")

    banked, used_later, kept = bank.wh, 0, 0
    if isinstance(scheme, NetMetering):
        netted = net(readings, home, tariff, scheme, bank.wh, choices)
        units, banked = netted.units, netted.bank
        used_later, kept = netted.used_later, netted.kept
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

    support = grid_support_rule(home, scheme) if isinstance(scheme, NetMetering) else None
    if support and (support.condition is None or choices.grid_support == "billed"):
        if support.units == "all_units_made":
            if readings.generated is None:
                raise ValueError("this bill needs the units that the solar plant made")
            used_later = readings.generated
        lines += _grid_support_lines(used_later, support)
    if support and support.until_then and kept:
        label = f"Units kept by the supplier, {support.until_then.percent_of_exports}% of exports"
        lines.append(Line("grid_support", label, kept, "Wh", None, 0, support.until_then.cite))

    credit = bank.paise
    if isinstance(scheme, NetBilling):
        lines += _export_lines(readings, scheme)
    elif isinstance(scheme, NetMetering) and isinstance(scheme.netting, Scaled):
        if scheme.netting.surplus_pays_charges:
            line, banked = _use_surplus(sum(line.paise for line in lines), banked, home, scheme)
            lines += [line] if line else []
        if readings.month.month != 3 or choices.march_charge == "taken":
            banked -= rounded(banked * scheme.netting.monthly_charge_percent, 100)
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
        choices=choices,
        missing=_missing(home, tariff, scheme),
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


def surplus_rate(home: Home, scheme: NetMetering) -> int | None:
    end = scheme.year_end
    if home.earlier_solar and end.rate_for_earlier_homes is not None:
        return end.rate_for_earlier_homes
    return end.rate


def _use_surplus(
    charges: int, banked: int, home: Home, scheme: NetMetering
) -> tuple[Line | None, int]:
    """Surplus units pay the month's charges, at the rate for unused units."""
    rate = surplus_rate(home, scheme)
    if not banked or not rate:
        return None, banked
    used = min(banked, ceil(charges * WH_RATE, rate))
    value = min(charges, rounded(used * rate, WH_RATE))
    label = "Surplus units used to pay the charges"
    return Line("solar", label, used, "Wh", -rate, -value, scheme.cite), banked - used


def settle(
    bank: Bank, home: Home, tariff: Tariff, choices: Choices | None = None
) -> tuple[Line, ...]:
    """What happens on 31 March to units and credit that were not used."""
    choices = choices or Choices()
    scheme = scheme_of(home, tariff)
    lines = []
    if isinstance(scheme, NetMetering) and bank.wh:
        end = scheme.year_end
        rate, label, cite = surplus_rate(home, scheme), "Unused units, paid", end.cite
        if end.last and choices.unknown_year_end == "last_known":
            rate, cite = end.last.rate, end.last.cite
            label = f"Unused units, paid at the rate for {end.last.year}"
        if rate is not None:
            lines.append(_energy("solar", label, bank.wh, -rate, cite))
        else:
            why = "lapsed" if end.kind == "lapses" else "rate not found, so not counted"
            lines.append(Line("solar", f"Unused units, {why}", bank.wh, "Wh", None, 0, cite))
    if scheme and bank.paise:
        label = "Unused credit, paid"
        lines.append(Line("solar", label, bank.paise, "paise", None, -bank.paise, scheme.cite))
    return tuple(lines)


def year(
    months: Iterable[Readings],
    home: Home,
    tariffs: Tariff | Iterable[Tariff],
    choices: Choices | None = None,
    bank: Bank | None = None,
) -> YearBill:
    """Consecutive months in order. The bank is settled after each March.

    Give one tariff for each period if the months cross a change of tariff.
    """
    known = (tariffs,) if isinstance(tariffs, Tariff) else tuple(tariffs)
    bank, bills, settlements = bank or Bank(), list[Bill](), list[Line]()
    for readings in months:
        if bills:
            after = bills[-1].month
            due = next_month(after)
            if readings.month != due:
                raise ValueError(f"expected {due:%B %Y}, found {readings.month:%B %Y}")
        fitting = [tariff for tariff in known if tariff.applies_on(readings.month)]
        if len(fitting) != 1:
            raise ValueError(f"{len(fitting)} tariffs cover {readings.month:%B %Y}, not one")
        bills.append(bill(readings, home, fitting[0], bank, choices))
        bank = bills[-1].bank
        if readings.month.month == 3:
            settlements += settle(bank, home, fitting[0], choices)
            bank = Bank()
    return YearBill(tuple(bills), tuple(settlements), bank)


def lowest_price(tariff: Tariff) -> int:
    """The least that one more unit from the grid can cost, before duty, as a rate."""
    prices, change = tariff.units, tariff.time_of_day
    first = prices.each_slab[0].rate
    if change is None:
        return first
    if change.kind == "per_unit":
        return first + min(0, *change.per_unit.values())
    share = min(change.percent.values())
    if change.above_units is None:
        return first * share // 100
    return min(first, *(slab.rate * share // 100 for slab in prices.whole_period))


def next_month(month: date) -> date:
    """The first day of the next month."""
    if month.month == 12:
        return date(month.year + 1, 1, 1)
    return month.replace(month=month.month + 1)
