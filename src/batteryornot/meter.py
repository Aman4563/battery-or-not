"""Turn a month of meter steps into the readings a bill needs."""

from calendar import monthrange
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from itertools import pairwise

from batteryornot.tariff import DAY, NetBilling, NetMetering, Scaled, Tariff, Zone


@dataclass(frozen=True)
class Step:
    """What the meter saw from start, for a number of minutes. Local time, energy in Wh."""

    start: datetime
    minutes: int
    imported: int
    exported: int
    generated: int | None = None
    """What the solar plant made. None if it wasn't measured."""


@dataclass(frozen=True)
class Readings:
    """One calendar month. Energy is split at every hour that matters to the tariff."""

    month: date
    """The first day of the month."""
    bounds: tuple[int, ...]
    """Minutes after midnight. Part i of the day runs from bounds[i] to bounds[i + 1]."""
    imported: tuple[int, ...]
    exported: tuple[int, ...]
    peak_w: int
    """The highest average draw over one step. Longer steps hide short peaks."""
    generated: int | None = None
    """What the solar plant made in the month. None if it wasn't measured."""

    def __post_init__(self) -> None:
        parts = len(self.bounds) - 1
        if self.month.day != 1:
            raise ValueError("the month is given by its first day")
        if len(self.imported) != parts or len(self.exported) != parts:
            raise ValueError("one amount is needed for each part of the day")
        if min(*self.imported, *self.exported, self.peak_w) < 0:
            raise ValueError("readings can't be negative")
        if self.generated is not None and (self.generated < 0 or self.used < 0):
            raise ValueError("a home can't send out more than it takes in and makes")

    @property
    def used(self) -> int:
        """Everything the home used, from the grid or its own plant. Battery losses count as use."""
        if self.generated is None:
            raise ValueError("this bill needs the units that the solar plant made")
        return sum(self.imported) + self.generated - sum(self.exported)

    def by_zone(self, amounts: tuple[int, ...], zones: tuple[Zone, ...]) -> dict[str, int]:
        return {
            zone.id: sum(
                amount
                for start, amount in zip(self.bounds, amounts, strict=False)
                if any(p.start <= start < p.end for p in zone.periods)
            )
            for zone in zones
        }


def day_bounds(tariff: Tariff) -> tuple[int, ...]:
    """Every minute of the day at which a price or a solar rule changes."""
    edges = {0, DAY}
    zones = list(tariff.zones)
    for scheme in tariff.solar:
        if isinstance(scheme, NetMetering) and isinstance(scheme.netting, Scaled):
            zones += scheme.netting.zones
        if isinstance(scheme, NetBilling) and scheme.peak:
            edges |= {scheme.peak.start, scheme.peak.end}
    edges |= {edge for zone in zones for p in zone.periods for edge in (p.start, p.end)}
    return tuple(sorted(edges))


def read_meter(steps: Iterable[Step], tariff: Tariff) -> Readings:
    """Add up one whole calendar month. A gap or overlap is an error, since it would hide units.

    A step that crosses a boundary is split by time, as if its energy were spread evenly.
    """
    ordered = sorted(steps, key=lambda step: step.start)
    if not ordered:
        raise ValueError("no steps")
    first = ordered[0].start
    at = month = datetime(first.year, first.month, 1)
    end = month + timedelta(days=monthrange(first.year, first.month)[1])
    bounds = day_bounds(tariff)
    imported, exported = [0] * (len(bounds) - 1), [0] * (len(bounds) - 1)
    peak = 0
    made = [step.generated for step in ordered if step.generated is not None]
    if made and (len(made) != len(ordered) or min(made) < 0):
        raise ValueError("give what the solar plant made for every step, or for none")
    for step in ordered:
        if step.start != at:
            raise ValueError(f"expected a step at {at}, found {step.start}")
        if step.minutes <= 0 or min(step.imported, step.exported) < 0:
            raise ValueError(f"bad step at {at}")
        at += timedelta(minutes=step.minutes)
        begin = step.start.hour * 60 + step.start.minute
        if begin + step.minutes > DAY:
            raise ValueError(f"the step at {step.start} runs past midnight")
        for part, (low, high) in enumerate(pairwise(bounds)):
            before = max(low - begin, 0)
            after = min(high - begin, step.minutes)
            if after > before:
                for total, energy in ((imported, step.imported), (exported, step.exported)):
                    # The difference of two running totals, so the pieces add up to the step.
                    total[part] += energy * after // step.minutes - energy * before // step.minutes
        peak = max(peak, (step.imported * 120 + step.minutes) // (2 * step.minutes))
    if at != end:
        raise ValueError(f"the month ends at {end}, but the steps end at {at}")
    return Readings(
        month.date(), bounds, tuple(imported), tuple(exported), peak, sum(made) if made else None
    )
