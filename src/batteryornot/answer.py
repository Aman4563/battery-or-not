"""Turn the yearly costs of every option into a sentence on whether a battery pays.

A battery costs its price spread over the years that it lasts, with interest. It lasts until its
years or its full cycles are used up, whichever comes first. What it saves is the difference in the
yearly costs without wear, so that nothing counts twice. At each price and lifetime, the run that is
kindest to the battery counts. So, for the range of prices and lives that sellers give, a "no"
means: not even in its kindest case.

The fuel surcharge changes from month to month, so it is a range too: from none to the highest rate
that an official text gives. A "no" has to hold at the end that is better for the battery, and a
"yes" at the end that is worse for it. No bill here has it. So a price or a lifetime in the sentence
is the one as billed, unless the sentence names the surcharge and says what holds at both ends.

Costs and savings are whole paise before they are compared. The same answer in another language
then needs the same whole numbers and no more.
"""

import functools
import itertools
import math
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from fractions import Fraction
from typing import Literal, NamedTuple

from batteryornot.bill import WH_RATE, ceil, rounded
from batteryornot.rules import DO_NOTHING
from batteryornot.tariff import Highest, Missing, parse_rate
from batteryornot.tariff import rupees as rate_in_rupees

Verdict = Literal["yes", "no", "depends"]
Shape = Literal["never", "below", "every"]

ENOUGH = Fraction(2)
"""How large the margin has to be for an answer to stand while a rule is in dispute, or while the
bill leaves out an item whose size isn't known.
"""
CAR_NAMED = 50_000
"""The least that moving the car's charge has to save in a year, in paise, to be named."""
OFFER_PRICES = (2_000, 200_000)
"""Rupees for each kWh. Outside these, an offer is not what a battery costs."""
OFFER_YEARS = 25
"""The longest warranty that is taken, and how far ahead a lifetime is looked for."""
BASIS_POINTS = 10_000

Ends = tuple[int, int]


@dataclass(frozen=True)
class Range:
    """What a battery may cost and how long it may last, from the least to the most."""

    price: Ends
    """Paise for each kWh of capacity, as sellers state it. All of it is taken as usable."""
    years: Ends
    cycles: Ends
    """Full charges and discharges."""
    interest: Ends
    """A year's interest in hundredths of a percent."""
    longest_assumed: bool = False
    """Whether the longest life is our assumption, which no seller promises."""
    own: bool = False
    """Whether this is one offer that a visitor gave: one price and its warranty."""
    capacity_wh: int | None = None
    """The size that a visitor's offer is for."""

    def __post_init__(self) -> None:
        for (low, high), least in zip(self.axes(), (0, 1, 1, 0), strict=True):
            if not least <= low <= high:
                raise ValueError("each range runs from a least value up to a most value")

    def axes(self) -> tuple[Ends, Ends, Ends, Ends]:
        return self.price, self.years, self.cycles, self.interest

    def offer(self, rupees: int, kwh: str, years: int, cycles: int | None = None) -> "Range":
        """One battery offered at a price, with its size and warranty, in place of the range."""
        if not isinstance(rupees, int):
            raise ValueError("The price of an offer is in whole rupees.")
        try:
            watt_hours = parse_rate(kwh) // 10
        except ValueError:
            watt_hours = 0
        if watt_hours <= 0:
            raise ValueError('The size of an offer is in kWh above zero, written like "5.12".')
        low, high = OFFER_PRICES
        if not low * watt_hours <= rupees * 1000 <= high * watt_hours:
            raise ValueError("No home battery costs outside Rs 2,000 to Rs 2,00,000 for each kWh.")
        if not isinstance(years, int) or not 1 <= years <= OFFER_YEARS:
            raise ValueError(f"A warranty is taken in whole years, from 1 to {OFFER_YEARS} years.")
        price = rounded(rupees * 100 * 1000, watt_hours)
        found = replace(
            self,
            price=(price, price),
            years=(years, years),
            longest_assumed=False,
            own=True,
            capacity_wh=watt_hours,
        )
        return found if cycles is None else replace(found, cycles=(cycles, cycles))


@dataclass(frozen=True)
class Option:
    """One way to run the home for one year, with a battery or without one."""

    cost: int
    """The bills, and the car's missed energy at our price for it. No wear, and no battery price."""
    billed_wh: int
    """The units on those bills, on which a fuel surcharge is charged."""
    discharged_wh: int = 0
    """What the battery gave."""


@dataclass(frozen=True)
class Contract:
    """A contract for more demand, which costs the home less than its own does. It ends the charge
    for what is drawn above the contract, and every option is billed on it.
    """

    own_w: int
    taken_w: int
    peak_w: int
    """The year's highest draw of the home without a battery, run in its cheapest way."""
    before: int
    """That home's bills of the year on its own contract, in paise."""
    after: int
    """The same on the contract that is taken."""
    car_moved: bool
    """Whether that way charges the car at another time than now."""


@dataclass(frozen=True)
class Results:
    """Every option under one way to read the rules."""

    reading: str
    without: Mapping[str, Option]
    """The options without a battery. Doing nothing and moving the car's charge have to be among
    them.
    """
    battery: Sequence[Option]
    """Every run with a battery: every rule or planner, at every setting tried."""
    missing: tuple[Missing, ...] = ()
    """What the bill leaves out for this home."""
    scheme: str | None = None
    disputed: bool = False
    """Whether sources disagree on whether the solar rules of this reading are in force."""
    rules: str | None = None
    """What this reading stands on, in everyday words, where the sentence has to say it."""
    left_out: str | None = None
    """A way of these rules that isn't worked out, as a whole sentence."""
    cuts: bool = False
    """Whether the year has power cuts. A battery then gives energy that is paid for and saves
    nothing on the bill.
    """
    contract: Contract | None = None
    """The contract that all of this is billed on, if it isn't the home's own."""


@dataclass(frozen=True)
class Turn:
    """Where the answer turns with the price, for a battery that lasts this many years."""

    years: int
    shape: Shape
    """"below": it pays only below the price. "every": it can pay at every price looked at.
    "never": it pays at none of them.
    """
    rupees: int | None
    """Rupees for each kWh, rounded up to the next hundred."""
    whole_rupees: int | None
    """That times the size, rounded up in the same way: the price of the whole battery."""


@dataclass(frozen=True)
class Answer:
    verdict: Verdict
    figures: Verdict
    """What the costs say on their own, before anything unknown."""
    depends_on: tuple[str, ...]
    """Any of "surcharge", "price", "years", "cycles", "interest", "reading", "dispute" and
    "missing".
    """
    margin: Fraction | None
    """For a "no" in the figures, how many times as much the battery would have to save to pay. For
    a "yes", how many times smaller the saving could be. Taken where the range and the surcharge are
    closest, while the sentence tells it as billed. None if the figures depend, or if the battery
    saves nothing anywhere.
    """
    turns: tuple[Turn, ...]
    """For the bill as it is, under the reading that is kindest to the battery."""
    turns_at_highest: tuple[Turn, ...]
    """The same at the highest surcharge. Empty if the sentence doesn't name the surcharge."""
    missing: tuple[str, ...]
    """All that the bill leaves out and could change the answer, for a page to list."""
    named: tuple[str, ...]
    """Those of them that the sentence names, because they could turn it."""
    hindsight: str | None
    """What to show beside "can pay", as whole sentences. None where the battery doesn't pay."""
    sentence: str


HINDSIGHT = (
    "This is for the way to run the battery that turned out cheapest, picked once the year was "
    "over. A battery in your home can't do that, so it can save less."
)
CUTS = (
    "A battery can also carry you through power cuts while its charge lasts. We count what that "
    "energy costs, and put no price on having light."
)


def yearly_cost(
    price: int,
    capacity_wh: int,
    years: int,
    cycles: int,
    rate: int,
    discharged_wh: int = 0,
) -> int:
    """What the battery costs in one year, in whole paise: its price spread over its life as an
    annuity. A full cycle is the capacity given out once.
    """
    return _each_year(
        price, capacity_wh, _worth(rate, _life(capacity_wh, years, cycles, discharged_wh))
    )


def _life(capacity_wh: int, years: int, cycles: int, discharged_wh: int) -> float:
    return min(years, cycles * capacity_wh / discharged_wh) if discharged_wh else years


def _each_year(price: int, capacity_wh: int, worth: float) -> int:
    return math.floor(price * capacity_wh / (1000 * worth) + 0.5)


@functools.lru_cache(maxsize=100_000)
def _worth(rate: int, years: float) -> float:
    """What one rupee at the end of each year of a life is worth today.

    It only adds, multiplies and divides, in a fixed order. Every language rounds those alike, while
    the powers of two libraries can differ in the last digit.
    """
    if not rate:
        return years
    # The logarithm of 1 + interest, as a series.
    step = rate / (2 * BASIS_POINTS + rate)
    log, term, n = 0.0, 2 * step, 1
    while log + term / n > log:
        log += term / n
        term *= step * step
        n += 2
    # What one rupee grows by over the life, as a series.
    grown = years * log
    gain, term, n = 0.0, grown, 1
    while gain + term > gain:
        gain += term
        n += 1
        term = term * grown / n
    return 1 / ((1 + 1 / gain) * (rate / BASIS_POINTS))


class _Saves(NamedTuple):
    """What a run saves in a year, in paise, and what the battery gave for it."""

    paise: int
    discharged_wh: int


_View = Sequence[Sequence[_Saves]]
"""The runs of each reading, with one way to take the surcharge."""
_Point = tuple[int, int, int, int]
"""A price, years, cycles and a rate."""


def answer(
    results: Sequence[Results],
    span: Range,
    capacity_wh: int,
    *,
    simulated: Sequence[str] = (),
) -> Answer:
    """A battery pays at a price and lifetime if one of its runs saves more than it costs."""
    fuel = _check(results, capacity_wh)
    most = fuel.highest if fuel else None
    if span.capacity_wh not in (None, capacity_wh):
        raise ValueError("the offer is for another size than the one that was run")

    surcharges = (0, most.with_duty) if most else (0,)
    ends = [[_saves(one, (rate,), max) for one in results] for rate in surcharges]
    kind = [_saves(one, surcharges, max) for one in results]
    unkind = [_saves(one, surcharges, min) for one in results]
    at_ends = [_figures(view, span, capacity_wh) for view in ends]
    figures: Verdict = "depends"
    margin = None
    if _figures(kind, span, capacity_wh) == "no":
        figures, margin = "no", _short_by(kind, span, capacity_wh)
    elif _figures(unkind, span, capacity_wh) == "yes":
        figures, margin = "yes", _spare(unkind, span, capacity_wh)

    missing = tuple(dict.fromkeys(g.plain for one in results for g in one.missing if g.plain))
    unknown = tuple(
        dict.fromkeys(g.plain for one in results for g in one.missing if g.plain and not g.highest)
    )
    # A rule in dispute needs a second set of rules beside it. A home on net billing has none.
    disputed = any(one.disputed for one in results) and len({one.scheme for one in results}) == 1

    # What is said without a word on the surcharge has to hold for the bill as it is.
    by_surcharge = False
    depends_on: tuple[str, ...] = ()
    named: tuple[str, ...] = ()
    shown: list[tuple[Verdict, tuple[Turn, ...]]] = [("no", ())]
    other: tuple[Turn, ...] = ()
    near: list[Fraction | None] = []
    if figures == "depends":
        shown = [
            (there, () if span.own else _turns(view, span, capacity_wh, max))
            for view, there in zip(ends, at_ends, strict=True)
        ]
        # The ends disagree, or they agree and an option that is cheaper in between may turn it.
        by_surcharge = shown[0] != shown[-1] or "depends" not in at_ends
        told = list(zip(ends, at_ends, strict=True))[: 2 if by_surcharge else 1]
        found = {
            name
            for view, there in told
            if there == "depends"
            for name in _deciders(view, span, capacity_wh)
        }
        depends_on = tuple(name for name in DECIDERS if name in found)
        # There is no margin to keep here.
        named = unknown
        if "reading" in found and not span.own:
            other = _turns(ends[0], span, capacity_wh, min)
    elif margin is not None and margin < ENOUGH and (disputed or unknown):
        measure = _spare if figures == "yes" else _short_by
        near = [measure(view, span, capacity_wh) for view in ends]
        # If the bill as it is keeps the margin, only the surcharge brings the other answer close.
        by_surcharge = near[0] is None or near[0] >= ENOUGH
        close = {*unknown, fuel.plain} if fuel and by_surcharge else {*unknown}
        named = tuple(name for name in missing if name in close)
        depends_on = ("dispute",) * disputed + ("missing",) * bool(named)
    depends_on = ("surcharge",) * by_surcharge + depends_on
    turns = shown[0][1]

    verdict: Verdict = "depends" if depends_on else figures
    car = _moving_the_car(results, surcharges)
    lasting = [_lasting(ends[0], span, capacity_wh)] if span.own and figures == "no" else []

    rules = tuple(dict.fromkeys(one.rules for one in results if one.rules))
    # Where the rules are named, a dispute about them is said there and not twice.
    aside = disputed and not rules
    said = []
    if figures == "depends":
        if by_surcharge and most:
            said += _by_surcharge(span, capacity_wh, depends_on, most, shown)
        else:
            said += _turning(span, capacity_wh, depends_on, turns, other)
        if aside:
            said.append("The solar rules used here are in dispute.")
        if named:
            said.append(f"{'Also not' if turns else 'Not'} in this bill: {_listed(named)}.")
    elif verdict == "depends":
        what = ["on solar rules that are in dispute"] if "dispute" in depends_on else []
        if named:
            what.append(f"on what isn't in this bill: {_listed(named)}")
        here = _close(span, figures, near[0], _subject(span, capacity_wh))
        said += [f"It depends {' and '.join(what)}. As billed here, {here}", *lasting]
        if by_surcharge and most:
            there = _close(span, figures, near[-1], "it")
            said.append(f"At a fuel surcharge of {_highest(most)} {there}")
    else:
        said.append(_plain(span, capacity_wh, figures))
        if aside:
            said.append("The solar rules used here are in dispute.")
        said += lasting
    if figures != "no":
        said.append(
            "That takes its price as the whole cost, and all of its stated size as usable."
            if span.own
            else "That leaves out installation and an inverter, and counts the whole stated size "
            "as usable."
        )
    if results[0].cuts:
        said.append(CUTS)
    said += _on_contract([one.contract for one in results if one.contract])
    if car >= CAR_NAMED:
        said.append(
            f"Charging the car at another time saves at least Rs {_grouped(car // 10_000 * 100)} a "
            "year, battery or not."
        )
    if rules:
        dispute = ", which are in dispute" if disputed else ""
        said.append(f"This is worked out under {_listed(rules)}{dispute}.")
    said += dict.fromkeys(one.left_out for one in results if one.left_out)
    sentence = " ".join(said)
    if simulated:
        sentence = f"With simulated {' and '.join(simulated)}: {sentence[0].lower()}{sentence[1:]}"
    return Answer(
        verdict,
        figures,
        depends_on,
        margin,
        turns,
        shown[-1][1] if by_surcharge else (),
        missing,
        named,
        None if figures == "no" else HINDSIGHT,
        sentence,
    )


def _check(results: Sequence[Results], capacity_wh: int) -> Missing | None:
    """Refuse what can't be compared, and give the surcharge that all of it is under."""
    if not results:
        raise ValueError("there are no results")
    if capacity_wh <= 0:
        raise ValueError("a battery needs a capacity")
    fuels = [[gap for gap in one.missing if gap.highest] for one in results]
    for one, fuel in zip(results, fuels, strict=True):
        if set(one.without) != set(results[0].without):
            raise ValueError("every reading needs the same options")
        if not set(one.without) - {DO_NOTHING.name} or DO_NOTHING.name not in one.without:
            raise ValueError("a battery is compared with more than doing nothing")
        if any(option.discharged_wh for option in one.without.values()):
            raise ValueError("an option without a battery can't have energy from one")
        if not one.battery:
            raise ValueError("no run with a battery")
        if [gap.highest for gap in fuel] != [gap.highest for gap in fuels[0]] or len(fuel) > 1:
            raise ValueError("every reading needs the same highest rate, and only one")
        if (one.cuts, _contract(one)) != (results[0].cuts, _contract(results[0])):
            raise ValueError("every reading needs the same power cuts and the same contract")
    return fuels[0][0] if fuels[0] else None


def _contract(one: Results) -> tuple[int, int] | None:
    return (one.contract.own_w, one.contract.taken_w) if one.contract else None


def _cost(option: Option, surcharge: int) -> int:
    return option.cost + rounded(option.billed_wh * surcharge, WH_RATE)


def _saves(
    one: Results, surcharges: Sequence[int], pick: Callable[[Iterable[int]], int]
) -> tuple[_Saves, ...]:
    """What each run saves beside the cheapest option without a battery.

    Every run meets every option at each surcharge, and `pick` takes one of those savings: max the
    end that is better for the battery, min the one that is worse for it.
    """
    without = [[_cost(option, rate) for rate in surcharges] for option in one.without.values()]
    found = []
    # A battery may always stay idle. The home then costs what it costs without one.
    for run in (*one.battery, *one.without.values()):
        own = [_cost(run, rate) for rate in surcharges]
        paise = min(pick(w - o for w, o in zip(them, own, strict=True)) for them in without)
        found.append(_Saves(paise, run.discharged_wh))
    return _unbeaten(found)


def _unbeaten(runs: Iterable[_Saves]) -> tuple[_Saves, ...]:
    """The runs that can matter. One that saves no more than another and gives out no less wears the
    battery no less, so it is never the kindest.
    """
    kept: list[_Saves] = []
    for run in sorted(runs, key=lambda run: (-run.paise, run.discharged_wh)):
        if not kept or run.discharged_wh < kept[-1].discharged_wh:
            kept.append(run)
    return tuple(kept)


def _enough(cost: int, saving: int) -> bool:
    """A tie does not pay, but a battery that costs nothing need not save anything."""
    return cost < saving or (cost == 0 and saving == 0)


def _run_cost(run: _Saves, capacity_wh: int, point: _Point) -> int:
    price, years, cycles, rate = point
    return yearly_cost(price, capacity_wh, years, cycles, rate, run.discharged_wh)


def _pays(runs: Sequence[_Saves], capacity_wh: int, point: _Point) -> bool:
    return any(_enough(_run_cost(run, capacity_wh, point), run.paise) for run in runs)


def _corners(span: Range) -> tuple[_Point, _Point]:
    """The point that is kindest to a battery, and the least kind one."""
    price, years, cycles, interest = span.axes()
    kindest = price[0], years[1], cycles[1], interest[0]
    hardest = price[1], years[0], cycles[0], interest[1]
    return kindest, hardest


def _figures(view: _View, span: Range, capacity_wh: int) -> Verdict:
    """A higher price or rate only raises the cost, and more years or cycles only lower it. So two
    corners of the ranges show everything that can happen inside them.
    """
    kindest, hardest = _corners(span)
    if all(_pays(runs, capacity_wh, hardest) for runs in view):
        return "yes"
    return "depends" if any(_pays(runs, capacity_wh, kindest) for runs in view) else "no"


def _short_by(view: _View, span: Range, capacity_wh: int) -> Fraction | None:
    """How many times as much the closest run would have to save. None if nothing saves at all."""
    kindest, _ = _corners(span)
    return min(
        (
            Fraction(_run_cost(run, capacity_wh, kindest), run.paise)
            for runs in view
            for run in runs
            if run.paise > 0
        ),
        default=None,
    )


def _spare(view: _View, span: Range, capacity_wh: int) -> Fraction | None:
    """How many times smaller the saving could be under every reading. None if it could be zero,
    because the battery costs nothing.
    """
    _, hardest = _corners(span)
    ratios = []
    for runs in view:
        each = [(run.paise, _run_cost(run, capacity_wh, hardest)) for run in runs if run.paise >= 0]
        if all(cost for _, cost in each):
            ratios.append(max(Fraction(saving, cost) for saving, cost in each))
    return min(ratios, default=None)


def _moving_the_car(results: Sequence[Results], surcharges: Sequence[int]) -> int:
    """What moving the car's charge saves at least, in paise, whatever the surcharge and reading."""
    return min(
        max(
            min(
                _cost(one.without[DO_NOTHING.name], rate) - _cost(option, rate)
                for rate in surcharges
            )
            for option in one.without.values()
        )
        for one in results
    )


def _cut(
    runs: Sequence[_Saves], span: Range, capacity_wh: int, years: int, cycles: int, rate: int
) -> int:
    """The lowest price for each kWh, in whole paise, at which no run pays. One more than the
    highest price looked at stands for all that is above it.
    """
    top = span.price[1] + 1
    found = 0
    for run in runs:
        if run.paise < 0:
            continue
        # A run pays while it costs less than this in a year.
        limit = max(run.paise, 1)
        worth = _worth(rate, _life(capacity_wh, years, cycles, run.discharged_wh))
        price = min(math.ceil((limit - 0.5) * (1000 * worth) / capacity_wh), top)
        # The cost is rounded, so the price that follows from it can be off by a little.
        while price < top and _each_year(price, capacity_wh, worth) < limit:
            price += 1
        while price and _each_year(price - 1, capacity_wh, worth) >= limit:
            price -= 1
        found = max(found, price)
    return found


DECIDERS = ("price", "years", "cycles", "interest", "reading")


def _deciders(view: _View, span: Range, capacity_wh: int) -> tuple[str, ...]:
    """What can by itself turn "pays" into "does not pay" somewhere inside the ranges.

    At each whole year, and for each reading, the battery pays at the prices below one value. That
    value is cut to the prices looked at: the lowest means none of them, one more than the highest
    means all. Two things differ only if their cut values do.
    """
    low, high = span.price
    years = range(span.years[0], span.years[1] + 1)
    fewest, most = span.cycles
    # Where the rated cycles stop or start to end a run's life, and both sides of that.
    used_up = {
        year * run.discharged_wh // capacity_wh + step
        for year in years
        for runs in view
        for run in runs
        for step in (0, 1)
    }
    cycles = sorted({fewest, most} | {c for c in used_up if fewest < c < most})
    least, top = span.interest
    rates = sorted({least + (top - least) * step // 4 for step in range(5)})

    @functools.cache
    def cut_of(n: int, year: int, cycle: int, rate: int) -> int:
        return max(_cut(view[n], span, capacity_wh, year, cycle, rate), low)

    def turning_places(n: int, held: tuple[int, int, int], axis: int) -> Iterable[int]:
        """Both sides of each place along the axis where this reading starts or stops paying at
        one end of the prices.
        """
        first, last = (span.years, span.cycles, span.interest)[axis - 1]

        def at(moved: int) -> int:
            key = [n, *held]
            key[axis] = moved
            return cut_of(*key)

        for limit in (low, high):
            start = at(first) > limit
            if start == (at(last) > limit):
                continue
            below, above = first, last
            while above - below > 1:
                middle = (below + above) // 2
                if (at(middle) > limit) == start:
                    below = middle
                else:
                    above = middle
            yield below
            yield above

    def places() -> Iterable[tuple[int, int, int, int]]:
        """Points of each reading, at each whole year, on both sides of where it turns."""
        for n, year in itertools.product(range(len(view)), years):
            for axis, others in ((3, span.cycles), (2, span.interest)):
                for other in others:
                    key = [year, other, 0] if axis == 3 else [year, 0, other]
                    for place in turning_places(n, (key[0], key[1], key[2]), axis):
                        key[axis - 1] = place
                        yield n, key[0], key[1], key[2]

    def between_readings() -> bool:
        """Whether the readings differ somewhere between the steps of the table."""
        return any(
            len({cut_of(m, year, cycle, rate) for m in range(len(view))}) > 1
            for _, year, cycle, rate in places()
        )

    def narrow(axis: str, n: int) -> bool:
        """Whether the axis decides between the steps of the table. A price turns from paying to
        not paying at some rate or cycle count; look on both sides of each such place.
        """
        index = {"years": 1, "cycles": 2, "interest": 3}[axis]
        ends = (span.years, span.cycles, span.interest)[index - 1]
        fixed = cycles if axis == "years" else years
        moving = 2 if axis == "interest" else 3
        for held, end in itertools.product(fixed, ends):
            key = [0, 0, 0]
            key[index - 1] = end
            key[(1 if axis == "years" else 0)] = held
            for place in turning_places(n, tuple(key), moving):  # type: ignore[arg-type]
                key[moving - 1] = place
                pair = []
                for value in ends:
                    key[index - 1] = value
                    pair.append(cut_of(n, *key))
                key[index - 1] = end
                if pair[0] != pair[1]:
                    return True
        return False

    table = {
        (n, year, cycle, rate): cut_of(n, year, cycle, rate)
        for n in range(len(view))
        for year in years
        for cycle in cycles
        for rate in rates
    }

    def differs(axis: int) -> bool:
        seen: dict[tuple[int, ...], int] = {}
        return any(
            seen.setdefault(key[:axis] + key[axis + 1 :], value) != value
            for key, value in table.items()
        )

    values = itertools.chain(table.values(), (cut_of(*key) for key in places()))
    found = ["price"] if any(low < value <= high for value in values) else []
    for axis, name in ((1, "years"), (2, "cycles"), (3, "interest"), (0, "reading")):
        if differs(axis) or (
            between_readings()
            if name == "reading"
            else any(narrow(name, n) for n in range(len(view)))
        ):
            found.append(name)
    return tuple(found)


def _turns(
    view: _View, span: Range, capacity_wh: int, pick: Callable[[Iterable[int]], int]
) -> tuple[Turn, ...]:
    """At both ends of the lifetime, the price below which a battery can pay: for the kindest
    reading where `pick` is max, and for the least kind where it is min.
    """
    low, high = span.price
    found = []
    for years in dict.fromkeys(span.years):
        price = pick(
            _cut(runs, span, capacity_wh, years, span.cycles[1], span.interest[0]) for runs in view
        )
        if price <= low:
            found.append(Turn(years, "never", None, None))
        elif price > high:
            found.append(Turn(years, "every", None, None))
        else:
            rupees = ceil(price, 10_000) * 100
            whole = ceil(rupees * capacity_wh, 100_000) * 100
            found.append(Turn(years, "below", rupees, whole))
    return tuple(found)


def _lasting(view: _View, span: Range, capacity_wh: int) -> str:
    """How long a visitor's offer would have to last to pay, counting its most rated charges.

    The charges can end a battery's life before its years do. Then no length of life helps.
    """
    fewest, most = span.cycles

    def first(rate: int, charges_run_out: bool) -> int | None:
        for years in range(span.years[0] + 1, OFFER_YEARS + 1):
            for runs in view:
                if not charges_run_out:
                    runs = [run._replace(discharged_wh=0) for run in runs]
                if _pays(runs, capacity_wh, (span.price[0], years, most, rate)):
                    return years
        return None

    least, top = span.interest
    without, with_loan = first(least, True), first(top, True)
    whose = ", the most that sellers claim," if fewest < most else ""
    spent = f"its {_grouped(most)} charges{whose} would be used up"
    never = f"it would not pay even if it lasted {OFFER_YEARS} years."
    if without is None:
        if first(least, False) is None:
            return never.capitalize()
        return f"{spent.capitalize()} before it paid for itself."
    if not top:
        return f"It would have to last {_years(without)}."
    loan = f"with a loan at {_percent(top)}"
    if with_loan is None:
        rest = (
            f"it would not pay even in {OFFER_YEARS}."
            if first(top, False) is None
            else f"{spent} first."
        )
        return f"It would have to last {_years(without)} without interest; {loan} {rest}"
    return f"It would have to last {_years(without)} without interest, or {with_loan} {loan}."


def _decimal(value: int, places: int) -> str:
    """A whole number of hundredths or thousandths, as a decimal without zeros at its end."""
    whole, part = divmod(value, 10**places)
    return f"{whole}.{part:0{places}}".rstrip("0").rstrip(".")


def _grouped(value: int) -> str:
    """A whole number with commas as in India: 1,20,000."""
    return re.sub(r"\B(?=(\d\d)*\d{3}$)", ",", str(value))


def _size(capacity_wh: int) -> str:
    return f"{_decimal(capacity_wh, 3)} kWh"


def _a_battery(capacity_wh: int) -> str:
    size = _size(capacity_wh)
    whole = size.split()[0].split(".")[0]
    article = "an" if whole.startswith("8") or whole in ("11", "18") else "a"
    return f"{article} {size} battery"


def _subject(span: Range, capacity_wh: int) -> str:
    return f"this {_size(capacity_wh)} offer" if span.own else _a_battery(capacity_wh)


def _percent(rate: int) -> str:
    return f"{_decimal(rate, 2)}%"


def _start(words: str) -> str:
    return words[0].upper() + words[1:]


def _loan(span: Range) -> str:
    top = span.interest[1]
    return f", also with a loan at up to {_percent(top)}" if top else ""


def _plain(span: Range, capacity_wh: int, figures: Verdict) -> str:
    """A yes or a no that stands."""
    yes = figures == "yes"
    subject = _subject(span, capacity_wh)
    if span.own:
        over = f"Over the {_years(span.years[0])} of its warranty"
        pays = f"can pay for itself here{_loan(span)}" if yes else "doesn't pay for itself here"
        said = f"{over}, {subject} {pays}."
    else:
        said = _start(_there(span, figures, (), subject))
    return f"{'Yes' if yes else 'No'}. {said}"


def _there(span: Range, figures: Verdict, turns: tuple[Turn, ...], subject: str) -> str:
    """What holds at one surcharge."""
    if span.own:
        pays = "doesn't pay" if figures == "no" else "can pay"
        tail = {"yes": _loan(span), "no": "", "depends": ", but not in every case"}[figures]
        over = f"over the {_years(span.years[0])} of its warranty"
        return f"{subject} {pays} for itself here {over}{tail}."
    if figures == "yes":
        return (
            f"{subject} can pay for itself here, at every price and lifetime we looked "
            f"at{_loan(span)}."
        )
    if figures == "no":
        return (
            f"{subject} doesn't pay for itself here, even at the lowest price and longest life we "
            "looked at."
        )
    if all(turn.shape == "every" for turn in turns):
        return (
            f"{subject} can pay here at every price and lifetime we looked at, but not in every "
            "case."
        )
    return _clauses(turns, span.years[1] if span.longest_assumed else None, subject)


def _highest(most: Highest) -> str:
    return f"Rs {rate_in_rupees(most.rate)} a unit, the highest that we found in an official text,"


def _by_surcharge(
    span: Range,
    capacity_wh: int,
    depends_on: tuple[str, ...],
    most: Highest,
    shown: Sequence[tuple[Verdict, tuple[Turn, ...]]],
) -> list[str]:
    """What holds without the surcharge, and what at the highest one."""
    said = ["It depends on the fuel surcharge, which changes from month to month."]
    subject = _subject(span, capacity_wh)
    at_most = f"at {_highest(most)}"
    (first, before), (last, after) = shown
    if shown[0] == shown[1]:
        said.append(f"Without it and {at_most} {_there(span, first, before, subject)}")
        said.append("In between it may." if first == "no" else "In between it may not.")
        return said
    said.append(f"Without it, {_there(span, first, before, subject)}")
    said.append(f"{_start(at_most)} {_there(span, last, after, 'it')}")
    others = _others(depends_on)
    if others:
        said.append(f"It also depends {_listed(others)}.")
    priced = any(turn.shape == "below" for turn in (*before, *after))
    if "reading" in depends_on and priced and not span.own:
        said.append(f"The prices above are for {MOST_KIND}.")
    return said


def _close(span: Range, figures: Verdict, margin: Fraction | None, subject: str) -> str:
    """How near the figures are to the other answer, at one surcharge."""
    over = f" over the {_years(span.years[0])} of its warranty" if span.own else ""
    if figures == "yes":
        if margin is None:
            return f"{subject} can pay{over}, whatever it saves."
        # The smallest whole percent less at which it no longer pays.
        less = ceil(100 * (margin.numerator - margin.denominator), margin.numerator)
        return f"{subject} can pay{over}, but not if it saved {less}% less."
    if margin is None:
        return f"{subject} saves nothing."
    more = f"more than {_times(margin)} as much" if margin >= Fraction(11, 10) else "a little more"
    it = "the battery" if span.own else "it"
    would = f"but {it} would only have" if margin < ENOUGH else f"and {it} would have"
    return f"{subject} doesn't pay{over}, {would} to save {more}."


def _times(margin: Fraction) -> str:
    """Rounded down, so that "more than" stays true."""
    if margin >= 10:
        return "10 times"
    whole, tenth = divmod(margin.numerator * 10 // margin.denominator, 10)
    return f"{whole}.{tenth} times" if tenth else f"{whole} times"


MOST_KIND = "the reading that helps a battery most"
LEAST_KIND = "the reading that helps a battery least"


def _others(depends_on: tuple[str, ...]) -> list[str]:
    """What an answer depends on beside the surcharge, the price and the years."""
    return [
        words
        for name, words in (
            ("cycles", "on how many charges it is good for"),
            ("interest", "on the interest rate"),
            ("reading", "on how the solar rules are read"),
        )
        if name in depends_on
    ]


def _turning(
    span: Range,
    capacity_wh: int,
    depends_on: tuple[str, ...],
    turns: tuple[Turn, ...],
    other: tuple[Turn, ...],
) -> list[str]:
    others = _others(depends_on)
    if span.own:
        return [
            f"Whether {_subject(span, capacity_wh)} pays over the {_years(span.years[0])} of its "
            f"warranty depends {_listed(others)}."
        ]
    assumed = span.years[1] if span.longest_assumed else None
    battery = _start(_a_battery(capacity_wh))
    differ = bool(other) and other != turns
    if all(turn.shape == "every" for turn in turns):
        said = [
            f"It depends {_listed(others)}. {battery} can pay here at every price and lifetime we "
            "looked at, but not in every case."
        ]
        if differ:
            said.append(f"Under {LEAST_KIND}, {_clauses(other, None, 'it')}")
        return said
    said = ["It depends.", _clauses(turns, assumed, battery)]
    if others:
        also = f"It also depends {_listed(others)}"
        if differ:
            said.append(
                f"{also}. The prices above are for {MOST_KIND}. Under the one that helps it "
                f"least, {_clauses(other, None, 'it')}"
            )
        else:
            said.append(f"{also}.")
    return said


def _on_contract(found: Sequence[Contract]) -> list[str]:
    """What the contract that fits saves without a battery."""
    if not found:
        return []
    before = [rounded(one.before, 100) for one in found]
    after = [rounded(one.after, 100) for one in found]
    saves = {old - new for old, new in zip(before, after, strict=True)}

    def pay(rupees: Sequence[int]) -> str:
        ends = dict.fromkeys((min(rupees), max(rupees)))
        return f"Rs {' to '.join(_grouped(end) for end in ends)}"

    most = max(found, key=lambda one: one.peak_w)
    draw = _decimal(ceil(most.peak_w, 100), 1)
    car = ", even if the car is charged at another time" if most.car_moved else ""
    least = "at least " if len(saves) > 1 else ""
    return [
        f"Your contract is for {_decimal(found[0].own_w, 3)} kW and you use up to {draw}{car}. One "
        f"for {_decimal(found[0].taken_w, 3)} kW ends the double charge and saves {least}Rs "
        f"{_grouped(min(saves))} a year: without a battery you would pay {pay(after)} and not "
        f"{pay(before)}. We compared the battery on that contract."
    ]


def _years(years: int) -> str:
    return f"{years} year{'s' if years > 1 else ''}"


def _clauses(turns: tuple[Turn, ...], assumed: int | None, subject: str) -> str:
    """The first clause names its subject. The second goes on from it."""
    if subject == "it" and all(turn.shape == "never" for turn in turns):
        return "it pays at none of those prices."
    said: list[str] = []
    priced = False
    for index, turn in enumerate(turns):
        lasts = f"if it lasts {turn.years if index else _years(turn.years)}"
        if turn.years == assumed:
            lasts += ", which no seller promises"
        before = turns[0].shape if index else None
        start = "" if index else f"{subject} "
        if turn.rupees is not None and turn.whole_rupees is not None:
            each = f"Rs {_grouped(turn.rupees)} per kWh{'' if priced else ' of its size'}"
            price = f"Rs {_grouped(turn.whole_rupees)} ({each})"
            priced = True
            only = "" if before == "below" else "only " if index else "pays only "
            said.append(f"{start}{only}below {price} {lasts}")
        elif turn.shape == "every":
            said.append(f"{start}can pay at every price we looked at {lasts}")
        elif before == "never":
            said.append(f"at none {lasts}")
        else:
            said.append(f"{start}pays at none of the prices we looked at {lasts}")
    return f"{', and '.join(said)}."


def _listed(words: Sequence[str]) -> str:
    if len(words) < 2:
        return "".join(words)
    return f"{', '.join(words[:-1])} and {words[-1]}"
