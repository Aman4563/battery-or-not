"""Electricity tariffs and solar schemes, each value tied to the document it was read in.

Rates are whole numbers of ten-thousandths of a rupee, so that every bill can be worked out exactly:
Rs 6.75 is 67500. The JSON files hold rates as strings, exactly as printed in the document.
"""

import re
from collections.abc import Iterator
from datetime import date
from functools import cache
from importlib.resources import files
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


Rate = Annotated[int, BeforeValidator(parse_rate)]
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


class Slab(Model):
    up_to: int | None
    """The last unit in the slab, or None for the final slab."""
    rate: Rate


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
        slabs = (*self.each_slab, *self.whole_period)
        limits = [slab.up_to for slab in slabs]
        if not slabs or limits[-1] is not None or None in limits[:-1]:
            raise ValueError("only the last slab has no limit")
        numbers = [limit for limit in limits if limit is not None]
        if numbers != sorted(set(numbers)):
            raise ValueError("slabs are out of order")
        return self


class TimeOfDay(Model):
    """Changes to the price of units by zone: a percentage of the rate, or rupees per unit."""

    kind: Literal["percent", "per_unit"]
    percent: dict[str, int] = {}
    per_unit: dict[str, Rate] = {}
    phases: Literal["any", "three_phase"]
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
    single_phase: Rate
    three_phase: Rate


class FixedByUnits(Model):
    """A monthly charge that depends on how many units the month used."""

    kind: Literal["by_units"]
    rows: Annotated[tuple[FixedRow, ...], Field(min_length=1)]
    cite: Cites


class FixedByPhase(Model):
    """A monthly charge that depends on the connection."""

    kind: Literal["by_phase"]
    single_phase: Rate
    three_phase: Rate
    per_10_kw_above_10_kw: Rate
    """For each 10 kW, or part of it, above the first 10 kW."""
    urban: Rate
    cite: Cites


class FixedByDemand(Model):
    """A monthly charge per kW, or part of a kW, of billing demand."""

    kind: Literal["by_demand"]
    per_kw: Rate
    least_percent_of_contract: int
    """Billing demand is never below this share of the contract demand."""
    excess_above_percent_of_contract: int
    excess_multiplier: int
    """Demand above the contract is charged at this multiple once it passes the line above."""
    cite: Cites


FixedCharge = Annotated[FixedByUnits | FixedByPhase | FixedByDemand, Field(discriminator="kind")]


class PerUnit(Model):
    label: str
    rate: Rate
    only: Literal["everyone", "prepaid"] = "everyone"
    cite: Cites


class MeterRent(Model):
    label: str
    single_phase: Rate
    three_phase: Rate
    only: Literal["everyone", "solar"] = "everyone"
    cite: Cites


class Duty(Model):
    percent: int = Field(gt=0, lt=100)
    on: Literal["energy", "energy_and_fixed"]
    """energy_and_fixed includes wheeling and time-of-day changes."""
    cite: Cites


class YearEnd(Model):
    """What happens to unused solar units on 31 March."""

    kind: Literal["paid", "lapses", "unknown"]
    rate: Rate | None = None
    cite: Cites

    @model_validator(mode="after")
    def _rate(self) -> Self:
        if (self.rate is not None) != (self.kind == "paid"):
            raise ValueError("a year-end rate goes with, and only with, a payment")
        return self


class AnyHour(Model):
    """Exports cancel imports in the same zone, then in any other zone, one for one."""

    kind: Literal["any_hour"]
    cancel_order: tuple[str, ...]
    """The zones in which left-over and banked units are used, first to last."""


class SameZone(Model):
    """Exports cancel imports in the same zone. What is left can only cancel imports in one zone."""

    kind: Literal["same_zone"]
    rest_counts_as: str


class Scaled(Model):
    """Exports cancel imports in the same zone. The rest is banked, and scaled on the way."""

    kind: Literal["scaled"]
    zones: tuple[Zone, ...]
    into_bank: dict[str, int]
    """Percent of a unit banked for each unit exported in the zone."""
    out_of_bank: dict[str, int]
    """Percent of a unit cancelled in the zone for each banked unit."""
    use_order: tuple[str, ...]
    unscaled_up_to_kw: int
    monthly_charge_percent: int

    @model_validator(mode="after")
    def _zones(self) -> Self:
        check_day(self.zones)
        ids = {zone.id for zone in self.zones}
        if any(set(names) != ids for names in (self.into_bank, self.out_of_bank, self.use_order)):
            raise ValueError("every zone needs both factors and a place in the order")
        return self


Netting = Annotated[AnyHour | SameZone | Scaled, Field(discriminator="kind")]


class NetMetering(Model):
    kind: Literal["net_metering"]
    id: str
    name: str
    status: Status
    min_kw: int | None
    max_kw: int | None
    netting: Netting
    time_of_day: bool
    """Whether time-of-day prices apply to a home on this scheme."""
    year_end: YearEnd
    notes: tuple[str, ...] = ()
    cite: Cites


class PeakExport(Model):
    """Hours in which an exported unit earns a percentage of the normal export rate."""

    start: Minute
    end: Minute
    percent: int = Field(gt=100)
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
    status: Status
    min_kw: int | None
    max_kw: int | None
    export_rate: Rate
    peak: PeakExport | None
    notes: tuple[str, ...] = ()
    cite: Cites


Scheme = Annotated[NetMetering | NetBilling, Field(discriminator="kind")]


class Missing(Model):
    """Something a real bill has that this file can't state, and why."""

    item: str
    why: str
    could_change_answer: bool
    searched_on: date
    cite: tuple[Cite, ...] = ()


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
            if isinstance(netting, AnyHour) and sorted(netting.cancel_order) != sorted(ids):
                raise ValueError("the cancel order must name every zone once")
        if self.duty is None and not any("duty" in gap.item.lower() for gap in self.missing):
            raise ValueError("a tariff without duty must list it as missing")
        return self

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
