"""Electricity tariffs and solar schemes, each value tied to the document it was read in.

Rates are whole numbers of ten-thousandths of a rupee, so that every bill can be worked out exactly:
Rs 6.75 is 67500. The JSON files hold rates as strings, exactly as printed in the document.
"""

import re
from collections.abc import Iterator
from datetime import date
from functools import cache
from importlib.resources import files
from itertools import pairwise
from typing import Annotated, Literal, Self

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, model_validator

SCALE = 10_000
"""How many rate units make one rupee."""

DAY = 24 * 60


def parse_rate(value: object) -> int:
    """A rate in rupees, such as "6.75" or "-0.85", in ten-thousandths of a rupee."""
    if not isinstance(value, str) or not re.fullmatch(r"-?\d+(\.\d{1,4})?", value):
        raise ValueError('a rate is a string of rupees with at most four decimals, like "6.75"')
    whole, _, part = value.removeprefix("-").partition(".")
    amount = int(whole) * SCALE + int(part.ljust(4, "0"))
    return -amount if value.startswith("-") else amount


def parse_time(value: object) -> int:
    """A time of day such as "23:30", in minutes after midnight. "24:00" is the end of the day."""
    if not isinstance(value, str) or not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d|24:00", value):
        raise ValueError('a time is a string like "06:00"')
    return int(value[:2]) * 60 + int(value[3:])


# The bounds are in rupees. They are wide, and catch a rate typed in paise or with a wrong sign.
UnitRate = Annotated[int, BeforeValidator(parse_rate), Field(ge=0, le=50 * SCALE)]
UnitChange = Annotated[int, BeforeValidator(parse_rate), Field(ge=-50 * SCALE, le=50 * SCALE)]
RentRate = Annotated[int, BeforeValidator(parse_rate), Field(ge=0, le=100 * SCALE)]
MonthlyRate = Annotated[int, BeforeValidator(parse_rate), Field(ge=0, le=2000 * SCALE)]
Minute = Annotated[int, BeforeValidator(parse_time)]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Source(Model):
    """A document. Only an official one may support a rate."""

    id: str
    kind: Literal["official", "copy", "report"]
    """official: on the publisher's own site. copy: the same law or order hosted elsewhere.
    report: news or commentary, used only to describe a dispute."""
    publisher: str
    title: str
    url: str = Field(pattern=r"^https://")
    dated: date | None
    read_on: date
    sha256: str | None = Field(pattern=r"^[0-9a-f]{64}$")
    """The file as downloaded. None for a web page, which can change without notice."""
    pages: int | None = Field(ge=1)
    """How many pages the file has. None for a web page."""

    @model_validator(mode="after")
    def _file(self) -> Self:
        if (self.sha256 is None) != (self.pages is None):
            raise ValueError("a file needs both a hash and a number of pages")
        return self


class Cite(Model):
    """Where in a document something was read. Pages count from 1 in the PDF file."""

    source: str
    page: int | None = Field(ge=1)
    where: str = Field(min_length=3)


Cites = Annotated[tuple[Cite, ...], Field(min_length=1)]


class Position(Model):
    says: str
    as_of: date
    cite: Cites


class Status(Model):
    """Whether a rule applies, and whether its meaning is settled.

    disputed: sources disagree on whether it is in force.
    unclear: it is in force, but its text can be read in more than one way.
    Both state every side, with the date each one is about.
    """

    state: Literal["in_force", "disputed", "unclear"]
    positions: tuple[Position, ...] = ()

    @model_validator(mode="after")
    def _sides(self) -> Self:
        if self.state != "in_force" and len({p.says for p in self.positions}) < 2:
            raise ValueError("an unsettled rule needs at least two different positions")
        if self.state == "in_force" and self.positions:
            raise ValueError("a rule in force has no opposing positions")
        return self


class Period(Model):
    start: Minute
    end: Minute


class Zone(Model):
    """A named part of the day, which may be in several pieces."""

    id: str
    periods: Annotated[tuple[Period, ...], Field(min_length=1)]


def check_day(zones: tuple[Zone, ...]) -> None:
    """Fail unless the zones cover the 24 hours once."""
    if len({zone.id for zone in zones}) != len(zones):
        raise ValueError("two zones have the same id")
    at = 0
    for period in sorted((p for z in zones for p in z.periods), key=lambda p: (p.start, p.end)):
        if period.end <= period.start:
            raise ValueError("a period ends before it starts; split it at midnight")
        if period.start != at:
            raise ValueError("zones leave a gap or overlap")
        at = period.end
    if at != DAY:
        raise ValueError("zones don't reach the end of the day")


def check_limits(limits: list[int | None]) -> None:
    """Fail unless the limits rise from above zero and only the last one is open."""
    if not limits or limits[-1] is not None or None in limits[:-1]:
        raise ValueError("only the last slab has no limit")
    numbers = [0, *(limit for limit in limits if limit is not None)]
    if any(high <= low for low, high in pairwise(numbers)):
        raise ValueError("slabs are out of order")


class Slab(Model):
    up_to: int | None
    """The last unit in the slab, or None for the final slab."""
    rate: UnitRate


class UnitPrices(Model):
    """The price of units before any time-of-day change.

    each_slab: each unit pays the rate of the slab it falls in.
    whole_period: above the last each_slab limit, one rate applies to every unit of the month.
    """

    each_slab: tuple[Slab, ...]
    whole_period: tuple[Slab, ...] = ()
    cite: Cites

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if not self.each_slab:
            raise ValueError("no slabs")
        check_limits([slab.up_to for slab in (*self.each_slab, *self.whole_period)])
        return self


class TimeOfDay(Model):
    """Changes to the price of units by zone: a percentage of the rate, or rupees per unit."""

    kind: Literal["percent", "per_unit"]
    percent: dict[str, Annotated[int, Field(ge=1, le=300)]] = {}
    per_unit: dict[str, UnitChange] = {}
    phases: Literal["any", "three_phase"]
    required: bool = False
    """Whether every home on this tariff is billed by time of day."""
    above_units: int | None
    """Applies only in a month with more units than this."""
    who: str
    cite: Cites

    @model_validator(mode="after")
    def _one_kind(self) -> Self:
        used, unused = (
            (self.percent, self.per_unit)
            if self.kind == "percent"
            else (self.per_unit, self.percent)
        )
        if not used or unused:
            raise ValueError("fill only the table that matches the kind")
        return self


class FixedRow(Model):
    up_to: int | None
    single_phase: MonthlyRate
    three_phase: MonthlyRate


class SolarFixed(Model):
    """What a home with solar pays: the row for all the units it used, whether or not they came
    from its own plant. It may choose a charge on its connected load instead.
    """

    units: Literal["all_units_used"]
    or_per_kw: MonthlyRate
    cite: Cites


class FixedByUnits(Model):
    """A monthly charge that depends on how many units the month used."""

    kind: Literal["by_units"]
    rows: tuple[FixedRow, ...]
    solar: SolarFixed | None = None
    cite: Cites

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        check_limits([row.up_to for row in self.rows])
        return self


class FixedByPhase(Model):
    """A monthly charge that depends on the connection."""

    kind: Literal["by_phase"]
    single_phase: MonthlyRate
    three_phase: MonthlyRate
    per_10_kw_above_10_kw: MonthlyRate
    """For each 10 kW, or part of it, above the first 10 kW."""
    urban: MonthlyRate
    cite: Cites


class FixedByDemand(Model):
    """A monthly charge per kW, or part of a kW, of billing demand."""

    kind: Literal["by_demand"]
    per_kw: MonthlyRate
    least_percent_of_contract: int = Field(ge=0, le=100)
    """Billing demand is never below this share of the contract demand."""
    excess_above_percent_of_contract: int = Field(ge=100, le=300)
    excess_multiplier: int = Field(ge=1, le=10)
    """Demand above the contract is charged at this multiple once it passes the line above."""
    max_kw_single_phase: int = Field(gt=0)
    """The largest load that a single-phase supply is given for."""
    cite: Cites


FixedCharge = Annotated[FixedByUnits | FixedByPhase | FixedByDemand, Field(discriminator="kind")]


class PerUnit(Model):
    label: str
    rate: UnitChange
    only: Literal["everyone", "prepaid"] = "everyone"
    cite: Cites

    @model_validator(mode="after")
    def _sign(self) -> Self:
        if self.rate < 0 and self.only == "everyone":
            raise ValueError("a charge that everyone pays can't be negative")
        return self


class MeterRent(Model):
    label: str
    single_phase: RentRate
    three_phase: RentRate
    only: Literal["everyone", "solar"] = "everyone"
    cite: Cites


class Duty(Model):
    percent: int = Field(gt=0, lt=100)
    on: Literal["energy", "energy_and_fixed"]
    """energy_and_fixed includes wheeling and time-of-day changes."""
    cite: Cites


class LastRate(Model):
    """The latest rate found for an earlier year, when this year's was not found."""

    rate: UnitRate
    year: str
    cite: Cites


class YearEnd(Model):
    """What happens to unused solar units on 31 March."""

    kind: Literal["paid", "lapses", "unknown"]
    rate: UnitRate | None = None
    rate_for_earlier_homes: UnitRate | None = None
    """For homes that had solar before the scheme's rules. None if they get the same rate."""
    last: LastRate | None = None
    cite: Cites

    @model_validator(mode="after")
    def _rates(self) -> Self:
        if (self.rate is not None) != (self.kind == "paid"):
            raise ValueError("a year-end rate goes with, and only with, a payment")
        if self.rate_for_earlier_homes is not None and self.kind != "paid":
            raise ValueError("a rate for earlier homes needs a payment")
        if self.last is not None and self.kind != "unknown":
            raise ValueError("an earlier year's rate is only for a rate that was not found")
        return self


class AnyHour(Model):
    """Exports cancel imports in the same zone, then in any other zone, one for one.

    No document says which zone comes first. Whoever works out the bill has to choose, and say so.
    """

    kind: Literal["any_hour"]


class SameZone(Model):
    """Exports cancel imports in the same zone. What is left can only cancel imports in one zone."""

    kind: Literal["same_zone"]
    rest_counts_as: str


class Scaled(Model):
    """Exports cancel imports in the same zone. The rest is banked, and scaled on the way."""

    kind: Literal["scaled"]
    zones: tuple[Zone, ...]
    into_bank: dict[str, Annotated[int, Field(ge=1, le=300)]]
    """Percent of a unit banked for each unit exported in the zone."""
    out_of_bank: dict[str, Annotated[int, Field(ge=1, le=300)]]
    """Percent of a unit cancelled in the zone for each banked unit."""
    use_order: tuple[str, ...]
    unscaled_up_to_kw: int = Field(ge=0)
    surplus_pays_charges: bool
    """Units left at the end of a month first pay its other charges, at the year-end rate."""
    monthly_charge_percent: int = Field(ge=0, lt=100)
    """Taken from the units that are then carried to the next month."""

    @model_validator(mode="after")
    def _zones(self) -> Self:
        check_day(self.zones)
        ids = {zone.id for zone in self.zones}
        if any(
            sorted(n) != sorted(ids) for n in (self.into_bank, self.out_of_bank, self.use_order)
        ):
            raise ValueError("every zone needs both factors and a place in the order")
        return self


Netting = Annotated[AnyHour | SameZone | Scaled, Field(discriminator="kind")]


class UntilThen(Model):
    """A share of every unit sent to the grid, kept by the supplier until grid support starts."""

    percent_of_exports: int = Field(gt=0, lt=100)
    plants_from: date
    """Only plants commissioned on or after this day."""
    cite: Cites


class GridSupport(Model):
    """A charge on larger solar homes for using the grid as a store."""

    units: Literal["all_units_made", "banked_units_used_outside_solar_hours"]
    rates: tuple[Slab, ...]
    above_kw: int = Field(gt=0)
    size_of: Literal["plant", "load"]
    condition: str | None
    """What had to happen before the charge applies. None if it applies from the start."""
    until_then: UntilThen | None = None
    cite: Cites

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        check_limits([slab.up_to for slab in self.rates])
        if self.until_then and self.condition is None:
            raise ValueError("a charge that already applies has nothing before it")
        return self


class Limits(Model):
    """Which solar homes a scheme is for. None means that the rules set no limit of that kind."""

    starts: date
    """The first day on which bills follow this scheme."""
    min_kw: int | None
    max_kw: int | None
    max_kw_single_phase: int | None
    within_load: bool
    """Whether the plant may not be larger than the connected or contracted load."""
    max_load_kw: int | None
    earlier_plants_stay: bool = False
    """Whether plants from before these rules stay on them whatever their size."""
    cite: Cites

    @model_validator(mode="after")
    def _order(self) -> Self:
        low = self.min_kw or 0
        if low < 0 or any(k is not None and k <= low for k in (self.max_kw, self.max_load_kw)):
            raise ValueError("the largest size must be above the smallest")
        return self


class NetMetering(Model):
    kind: Literal["net_metering"]
    id: str
    name: str
    plain: str | None = None
    """What an answer worked out on these rules says that it stands on."""
    left_out: str | None = None
    """A way of these rules that isn't worked out, as a whole sentence for the answer."""
    status: Status
    limits: Limits
    netting: Netting
    time_of_day: bool
    """Whether time-of-day prices apply to a home on this scheme."""
    grid_support: GridSupport | None
    year_end: YearEnd
    notes: tuple[str, ...] = ()
    cite: Cites


class PeakExport(Model):
    """Hours in which an exported unit earns a percentage of the normal export rate."""

    start: Minute
    end: Minute
    percent: int = Field(gt=100, le=300)
    cite: Cites

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.end <= self.start:
            raise ValueError("a period ends before it starts; split it at midnight")
        return self


class NetBilling(Model):
    kind: Literal["net_billing"]
    id: str
    name: str
    plain: str | None = None
    """What an answer worked out on these rules says that it stands on."""
    left_out: str | None = None
    """A way of these rules that isn't worked out, as a whole sentence for the answer."""
    status: Status
    limits: Limits
    export_rate: UnitRate
    peak: PeakExport | None
    notes: tuple[str, ...] = ()
    cite: Cites


Scheme = Annotated[NetMetering | NetBilling, Field(discriminator="kind")]


class Highest(Model):
    """The most that an official text gives for a charge on each unit that keeps changing."""

    rate: Annotated[int, BeforeValidator(parse_rate), Field(gt=0, le=50 * SCALE)]
    duty: UnitRate | None
    """The electricity duty on it, for each unit. None where the tariff's duty isn't known."""
    when: str
    """When it was charged, and to whom."""
    cite: Cites

    @property
    def with_duty(self) -> int:
        """What it adds to the price of a unit, as far as the duty is known."""
        return self.rate + (self.duty or 0)


class Missing(Model):
    """Something a real bill has that this file can't state, and why."""

    item: str
    plain: str | None = None
    """The item in everyday words, for the sentence. Given if it could change an answer."""
    highest: Highest | None = None
    """For a charge on each unit. An answer is worked out without it and at this rate."""
    only: Literal["homes_without_solar"] | None = None
    """The homes that the item is about, where it isn't every home."""
    about: Literal["duty", "year_end", "subsidy", "grid_support", "other"]
    why: str
    could_change_answer: bool
    above_load_kw: int | None = None
    """Matters only to homes with a larger connected load than this."""
    searched_on: date
    cite: tuple[Cite, ...] = ()

    @model_validator(mode="after")
    def _plain(self) -> Self:
        if (self.plain is not None) != self.could_change_answer:
            raise ValueError("an item that could change an answer, and only one, has plain words")
        return self


class Tariff(Model):
    id: str
    state: str
    supplier: str
    covers: str
    valid_from: date
    valid_to: date
    status: Status
    zones: tuple[Zone, ...]
    units: UnitPrices
    time_of_day: TimeOfDay | None
    per_unit: tuple[PerUnit, ...]
    fixed: FixedCharge
    meter_rent: tuple[MeterRent, ...]
    duty: Duty | None
    solar: tuple[Scheme, ...]
    missing: tuple[Missing, ...]

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        check_day(self.zones)
        ids = {zone.id for zone in self.zones}
        if self.time_of_day and set(self.time_of_day.percent or self.time_of_day.per_unit) != ids:
            raise ValueError("time-of-day prices don't match the zones")
        if self.valid_to < self.valid_from:
            raise ValueError("the tariff ends before it starts")
        if len({scheme.id for scheme in self.solar}) != len(self.solar):
            raise ValueError("two solar schemes have the same id")
        for scheme in self.solar:
            if not isinstance(scheme, NetMetering):
                continue
            netting = scheme.netting
            if isinstance(netting, SameZone) and netting.rest_counts_as not in ids:
                raise ValueError("left-over units count as a zone that doesn't exist")
        gaps = {gap.about for gap in self.missing}
        ends = {s.year_end.kind for s in self.solar if isinstance(s, NetMetering)}
        if self.duty is None and "duty" not in gaps:
            raise ValueError("a tariff without duty must list it as missing")
        if "unknown" in ends and "year_end" not in gaps:
            raise ValueError("an unknown year-end rate must be listed as missing")
        self._check_highest([gap.highest for gap in self.missing if gap.highest])
        return self

    def _check_highest(self, found: list[Highest]) -> None:
        if len(found) > 1:
            raise ValueError("only one item can have a highest rate")
        for most in found:
            if (most.duty is None) != (self.duty is None):
                raise ValueError("the duty on a charge is known if the tariff's duty is")
            if self.duty and most.duty and most.duty * 100 != most.rate * self.duty.percent:
                raise ValueError("the duty on a charge is the tariff's own percentage, or none")

    def applies_on(self, day: date) -> bool:
        return self.valid_from <= day <= self.valid_to


def cited(value: object, path: str = "") -> Iterator[tuple[str, Model, Cite]]:
    """Every citation inside a model, with its path and the model that holds it."""
    if isinstance(value, Model):
        for name in type(value).model_fields:
            child = getattr(value, name)
            here = f"{path}.{name}" if path else name
            if name == "cite":
                yield from ((path, value, cite) for cite in child)
            else:
                yield from cited(child, here)
    elif isinstance(value, tuple):
        for index, child in enumerate(value):
            yield from cited(child, f"{path}[{index}]")


DISPUTE_ONLY = (Position, Missing)
"""The only places where a report may be cited."""


def problems(tariff: Tariff, known: dict[str, Source]) -> list[str]:
    """Citations that can't support what they are attached to."""
    found = []
    supported: dict[str, bool] = {}
    for path, holder, cite in cited(tariff):
        where = f"{tariff.id}: {path}"
        source = known.get(cite.source)
        if source is None:
            found.append(f"{where}: unknown source {cite.source!r}")
            continue
        if source.sha256 is not None and cite.page is None:
            found.append(f"{where}: no page given for {cite.source!r}")
        if cite.page is not None and cite.page > (source.pages or 0):
            found.append(f"{where}: {cite.source!r} has no page {cite.page}")
        if isinstance(holder, DISPUTE_ONLY):
            continue
        supported[where] = supported.get(where, False) or source.kind == "official"
        if source.kind == "report":
            found.append(f"{where}: a report can't support a rate or rule")
    found += [f"{where}: no official source" for where, ok in supported.items() if not ok]
    return found


def _read(name: str) -> str:
    return (files("batteryornot") / "tariffs" / name).read_text(encoding="utf-8")


class _Sources(Model):
    sources: tuple[Source, ...]


@cache
def sources() -> dict[str, Source]:
    listed = _Sources.model_validate_json(_read("sources.json")).sources
    by_id = {source.id: source for source in listed}
    if len(by_id) != len(listed):
        raise ValueError("two sources have the same id")
    return by_id


@cache
def tariff_ids() -> tuple[str, ...]:
    folder = files("batteryornot") / "tariffs"
    names = (item.name for item in folder.iterdir())
    return tuple(
        sorted(
            n.removesuffix(".json") for n in names if n.endswith(".json") and n != "sources.json"
        )
    )


def parse(text: str | bytes, known: dict[str, Source]) -> Tariff:
    tariff = Tariff.model_validate_json(text)
    if found := problems(tariff, known):
        raise ValueError("\n".join(found))
    return tariff


@cache
def load(tariff_id: str) -> Tariff:
    if tariff_id not in tariff_ids():
        raise KeyError(f"no tariff {tariff_id!r}; known: {', '.join(tariff_ids())}")
    tariff = parse(_read(f"{tariff_id}.json"), sources())
    if tariff.id != tariff_id:
        raise ValueError(f"{tariff_id}.json holds {tariff.id!r}")
    return tariff


def rupees(rate: int) -> str:
    """A rate as printed: at least two decimals, and more only if they matter."""
    whole, part = divmod(abs(rate), SCALE)
    decimals = f"{part:04d}".rstrip("0").ljust(2, "0")
    return f"{'-' if rate < 0 else ''}{whole}.{decimals}"
