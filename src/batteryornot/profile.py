"""Tables about the real homes, in Markdown: how many can be used, why the others can't, and what
the usable tuning homes look like. Of the homes that are kept apart, only their number and the
reasons are in here.
"""

from calendar import monthrange
from collections.abc import Iterable, Iterator, Mapping, Sequence
from itertools import pairwise
from typing import get_args

from batteryornot.listing import Group, Home
from batteryornot.real_homes import (
    FEW_HOURS,
    LONG_GAP,
    MONTHS,
    NO_DONOR,
    NO_USE,
    SOURCE_ENDS,
    Dropped,
    HomeLoad,
    dropped_by_reason,
)
from batteryornot.screening import Screened

LINES = (50, 100, 250, 300, 500)
"""Units a month at which a rate or a fixed charge changes in one of the three tariffs."""


def monthly(home: HomeLoad) -> tuple[int, ...]:
    """Wh in each month of the year."""
    ends = [0]
    for month in MONTHS:
        ends.append(ends[-1] + 24 * monthrange(*month)[1])
    return tuple(sum(home.load[start:end]) for start, end in pairwise(ends))


def bands(homes: Iterable[HomeLoad]) -> dict[str, int]:
    """How many months lie between two lines. A month on a line is below it, as in a tariff."""
    months = [wh for home in homes for wh in monthly(home)]
    names = [f"up to {LINES[0]}", *(f"{low} to {high}" for low, high in pairwise(LINES))]
    edges = pairwise((-1, *(line * 1000 for line in LINES)))
    found = {
        name: sum(low < wh <= high for wh in months)
        for name, (low, high) in zip(names, edges, strict=True)
    }
    return found | {f"over {LINES[-1]}": sum(wh > LINES[-1] * 1000 for wh in months)}


def _row(*cells: object) -> str:
    return f"| {' | '.join(map(str, cells))} |"


def _counts(homes: Sequence[Home], why_not: Mapping[str, frozenset[str]]) -> Iterator[str]:
    """Homes that can be used, and the reasons of the others, for each city and group."""
    there = {(home.city, home.group) for home in homes}
    places = [
        (city, group)
        for city in sorted({city for city, _ in there})
        for group in get_args(Group)
        if (city, group) in there
    ]
    inside = [
        [why_not[home.home] for home in homes if (home.city, home.group) == place]
        for place in places
    ]
    dropped = [dropped_by_reason(Dropped(why) for why in one if why) for one in inside]
    yield "| | " + " | ".join(f"{city} {group}" for city, group in places) + " | All |"
    yield "|---" * (len(places) + 2) + "|"
    yield _row("Homes", *map(len, inside), len(homes))
    usable = [sum(not why for why in one) for one in inside]
    yield _row("**Can be used**", *usable, f"**{sum(usable)}**")
    for reason in (LONG_GAP, FEW_HOURS, NO_USE, NO_DONOR, SOURCE_ENDS):
        if any(one[reason] for one in dropped):
            counts = [one[reason] for one in dropped]
            yield _row(f"No: {reason}", *counts, sum(counts))


def _homes(homes: Sequence[Home], loads: Mapping[str, HomeLoad]) -> Iterator[str]:
    """The usable tuning homes. A home that is kept apart is never shown here, even if its year has
    been opened and is among the loads.
    """
    tuning = {home.home for home in homes if home.group == "tuning"}
    loads = {name: load for name, load in loads.items() if name in tuning}
    if not loads:
        yield "No tuning home can be used, so there is none to describe."
        return
    yield "The tuning homes that can be used:"
    yield ""
    yield _row("Units in a month", "Months of these homes")
    yield "|---|---|"
    for name, count in bands(loads.values()).items():
        yield _row(name, count)
    yield ""
    yield _row(
        "Home",
        "Units in the year",
        "Units in a month",
        "Most in an hour, kWh",
        "Hours filled",
        "From at most, days",
        "Hours off, as recorded",
        "Hours counted as a cut",
        "Hours without a record, counted as on",
    )
    yield "|---" * 9 + "|"
    for name, home in loads.items():
        months, cuts = monthly(home), home.grid.count(False)
        off = 60 * cuts - home.on_lost + home.off_ignored
        yield _row(
            name,
            f"{sum(months) / 1000:,.0f}",
            f"{min(months) / 1000:,.0f} to {max(months) / 1000:,.0f}",
            f"{max(home.load) / 1000:.1f}",
            f"{home.filled_share:.1%}",
            home.farthest_donor,
            f"{off / 60:,.1f}",
            f"{cuts:,}",
            f"{home.assumed_on / 60:,.1f}",
        )


def profile(homes: Sequence[Home], found: Screened) -> Iterator[str]:
    yield "By the rules as first written:"
    yield ""
    yield from _counts(homes, {home: verdict.first for home, verdict in found.verdicts.items()})
    yield ""
    yield "By the changed rules:"
    yield ""
    yield from _counts(homes, {home: verdict.now for home, verdict in found.verdicts.items()})
    yield ""
    yield from _homes(homes, found.loads)
