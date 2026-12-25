"""Turn the yearly costs of every option into a sentence on whether a battery pays.

A battery costs its price spread over the years that it lasts, with interest. It lasts until its
years or its full cycles are used up, whichever comes first. What it saves is the difference in the
yearly costs without wear, so that nothing counts twice. At each price and lifetime, the run that is
best for the battery counts. So a "no" means: not even at its best.
"""

import itertools
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from fractions import Fraction
from typing import Literal

from batteryornot.rules import DO_NOTHING
from batteryornot.tariff import Missing

Verdict = Literal["yes", "no", "depends"]
Shape = Literal["never", "below", "every"]

ENOUGH = 2
"""How large the margin has to be for an answer to stand while something is unknown."""
BASIS_POINTS = 10_000

Ends = tuple[int, int]


@dataclass(frozen=True)
class Range:
    """What a battery may cost and how long it may last, from the least to the most."""

    price: Ends
    """Paise for each kWh of usable capacity."""
    years: Ends
    cycles: Ends
    """Full charges and discharges."""
    interest: Ends
    """A year's interest in hundredths of a percent."""
    longest_assumed: bool = False
    """Whether the longest life is our assumption, which no seller promises."""
    own: bool = False
    """Whether this is one offer that a visitor gave: one price and its warranty."""

    def __post_init__(self) -> None:
        for (low, high), least in zip(self.axes(), (1, 1, 1, 0), strict=True):
            if not least <= low <= high:
                raise ValueError("each range runs from a least value up to a most value")

    def axes(self) -> tuple[Ends, Ends, Ends, Ends]:
        return self.price, self.years, self.cycles, self.interest

    def offer(self, price: int, years: int, cycles: int | None = None) -> "Range":
        """One battery offered at one price with one lifetime, in place of the range."""
        found = replace(
            self, price=(price, price), years=(years, years), longest_assumed=False, own=True
        )
        return found if cycles is None else replace(found, cycles=(cycles, cycles))


@dataclass(frozen=True)
class BatteryRun:
    """One way to run the home with the battery, for one year."""

    cost: int
    """The bills, and the car's missed energy at our price for it. No wear, and no battery price."""
    discharged_wh: int
    """What the battery gave."""


@dataclass(frozen=True)
class Results:
    """Every option under one way to read the rules."""

    reading: str
    without: Mapping[str, int]
    """The cost of each option without a battery, as `BatteryRun.cost`. Doing nothing and moving
    the car's charge have to be among them.
    """
    battery: Sequence[BatteryRun]
    """Every run with a battery: every rule or planner, at every setting tried."""
    missing: tuple[Missing, ...] = ()
    """What the bill leaves out for this home."""
    scheme: str | None = None
    disputed: bool = False
    """Whether sources disagree on whether the solar rules of this reading are in force."""


@dataclass(frozen=True)
class Turn:
    """Where the answer turns with the price, for a battery that lasts this many years."""

    years: int
    shape: Shape
    """"below": it pays only below the price. "every" and "never" hold at every price looked at."""
    rupees: int | None
    """Rupees for each kWh, rounded up to the next hundred."""


@dataclass(frozen=True)
class Answer:
    verdict: Verdict
    figures: Verdict
    """What the costs say on their own, before anything unknown."""
    depends_on: tuple[str, ...]
    """Any of "price", "years", "cycles", "interest", "reading", "dispute" and "missing"."""
    margin: Fraction | None
    """For a "no" in the figures, how many times as much the battery would have to save to pay. For
    a "yes", how many times smaller the saving could be. Taken where the range is closest. None if
    the figures depend, or if the battery saves nothing anywhere.
    """
    turns: tuple[Turn, ...]
    missing: tuple[str, ...]
    """What the bill leaves out and could change the answer."""
    sentence: str


def yearly_cost(
    price: int,
    capacity_wh: int,
    years: int,
    cycles: int,
    rate: int,
    discharged_wh: int = 0,
) -> Fraction:
    """What the battery costs in one year, in paise: its price spread over its life as an annuity.

    A full cycle is the usable capacity given out once.
    """
    life = Fraction(years)
    if discharged_wh:
        life = min(life, Fraction(cycles * capacity_wh, discharged_wh))
    whole = Fraction(price * capacity_wh, 1000)
    if not rate:
        return whole / life
    interest = rate / BASIS_POINTS
    return whole * Fraction(interest / (1 - (1 + interest) ** -float(life)))


def answer(
    results: Sequence[Results],
    span: Range,
    capacity_wh: int,
    *,
    simulated: Sequence[str] = (),
) -> Answer:
    """A battery pays at a price and lifetime if one of its runs saves more than it costs."""
    _check(results, capacity_wh)

    def ratio(one: Results, point: tuple[int, int, int, int]) -> Fraction:
        """Saving divided by cost, for the run where that is largest. It pays if this is over 1."""
        price, years, cycles, rate = point
        without = min(one.without.values())
        return max(
            (without - run.cost)
            / yearly_cost(price, capacity_wh, years, cycles, rate, run.discharged_wh)
            for run in one.battery
        )

    # A higher price or rate only raises the cost, and more years or cycles only lower it. So the
    # ends of the ranges show everything that can happen inside them.
    ends = list(itertools.product((0, 1), repeat=4))
    ratios = {
        (n, end): ratio(one, tuple(axis[i] for axis, i in zip(span.axes(), end, strict=True)))  # type: ignore[arg-type]
        for n, one in enumerate(results)
        for end in ends
    }
    pays = {key: value > 1 for key, value in ratios.items()}
    figures: Verdict = "yes" if all(pays.values()) else "depends" if any(pays.values()) else "no"

    missing = tuple(
        dict.fromkeys(gap.plain for one in results for gap in one.missing if gap.plain is not None)
    )
    # A rule in dispute needs a second set of rules beside it. A home on net billing has none.
    disputed = any(one.disputed for one in results) and len({one.scheme for one in results}) == 1

    margin = None
    if figures == "yes":
        worst = (1, 0, 0, 1)
        margin = min(ratios[n, worst] for n in range(len(results)))
    elif figures == "no":
        best = (0, 1, 1, 0)
        closest = max(ratios[n, best] for n in range(len(results)))
        margin = 1 / closest if closest > 0 else None

    depends_on: list[str] = []
    turns: tuple[Turn, ...] = ()
    if figures == "depends":
        for axis, name in enumerate(("price", "years", "cycles", "interest")):
            if any(
                pays[n, end] != pays[n, (*end[:axis], 1, *end[axis + 1 :])]
                for n, end in pays
                if not end[axis]
            ):
                depends_on.append(name)
        if any(pays[n, end] != pays[0, end] for n, end in pays):
            depends_on.append("reading")
        if set(depends_on) - {"reading"} and not span.own:
            turns = _turns(results, span, capacity_wh)
    elif margin is not None and margin < ENOUGH:
        depends_on += ["dispute"] * disputed + ["missing"] * bool(missing)

    verdict: Verdict = "depends" if depends_on else figures
    car = all(min(one.without.values()) < one.without[DO_NOTHING.name] for one in results)
    sentence = _sentence(span, verdict, figures, depends_on, margin, turns, missing, disputed, car)
    if simulated:
        sentence = f"With simulated {' and '.join(simulated)}: {sentence[0].lower()}{sentence[1:]}"
    return Answer(verdict, figures, tuple(depends_on), margin, turns, missing, sentence)


def _check(results: Sequence[Results], capacity_wh: int) -> None:
    if not results:
        raise ValueError("there are no results")
    if capacity_wh <= 0:
        raise ValueError("a battery needs a capacity")
    for one in results:
        if set(one.without) != set(results[0].without):
            raise ValueError("every reading needs the same options")
        if not set(one.without) - {DO_NOTHING.name} or DO_NOTHING.name not in one.without:
            raise ValueError("a battery is compared with more than doing nothing")
        if not one.battery:
            raise ValueError("no run with a battery")


def _turns(results: Sequence[Results], span: Range, capacity_wh: int) -> tuple[Turn, ...]:
    """At both ends of the lifetime, the price below which a battery can pay."""

    def price(one: Results, years: int, cycles: int, rate: int) -> Fraction:
        """The price for each kWh, in paise, at which the best run breaks even."""
        without = min(one.without.values())
        return max(
            (without - run.cost)
            / yearly_cost(1, capacity_wh, years, cycles, rate, run.discharged_wh)
            for run in one.battery
        )

    found = []
    for years in dict.fromkeys(span.years):
        # The kindest to a battery, and the unkindest.
        most = max(price(one, years, span.cycles[1], span.interest[0]) for one in results)
        least = min(price(one, years, span.cycles[0], span.interest[1]) for one in results)
        if most <= span.price[0]:
            found.append(Turn(years, "never", None))
        elif least > span.price[1]:
            found.append(Turn(years, "every", None))
        else:
            hundreds = -(-most.numerator // (most.denominator * 100 * 100))
            found.append(Turn(years, "below", hundreds * 100))
    return tuple(found)


def _sentence(
    span: Range,
    verdict: Verdict,
    figures: Verdict,
    depends_on: list[str],
    margin: Fraction | None,
    turns: tuple[Turn, ...],
    missing: tuple[str, ...],
    disputed: bool,
    car: bool,
) -> str:
    """One that says a battery can pay also says what was taken in its favour."""
    said = _said(span, verdict, figures, depends_on, margin, turns, missing, disputed, car)
    if figures == "no":
        return said
    if span.own:
        return (
            f"{said} That takes its price as the whole cost, and all of its stated size as usable."
        )
    return (
        f"{said} That counts the battery alone, with no installation or inverter, and takes all of "
        "its stated size as usable."
    )


def _said(
    span: Range,
    verdict: Verdict,
    figures: Verdict,
    depends_on: list[str],
    margin: Fraction | None,
    turns: tuple[Turn, ...],
    missing: tuple[str, ...],
    disputed: bool,
    car: bool,
) -> str:
    gaps = _listed(missing)
    warranty = f"over the {_years(span.years[0])} of its warranty" if span.own else ""
    if figures == "depends":
        return " ".join(_turning(span, depends_on, turns, missing, disputed))
    if verdict == "depends" and margin is not None:
        what = []
        if disputed:
            what.append("on solar rules that are in dispute")
        if missing:
            what.append(f"on what isn't in this bill: {gaps}")
        close = _close(figures, margin, warranty)
        return f"It depends {' and '.join(what)}. As billed here, {close}"

    if span.own:
        start = "Yes" if verdict == "yes" else "No"
        pays = "can pay" if verdict == "yes" else "doesn't pay"
        said = [f"{start}. {warranty.capitalize()}, this offer {pays} for itself here."]
        if verdict == "no" and car:
            said.append("Changing when the car charges does lower the bill.")
    elif verdict == "yes":
        said = [
            "Yes. A home battery can pay for itself here, at every price and lifetime we looked at."
        ]
    else:
        said = [
            "No. A home battery doesn't pay for itself here, even at the lowest price and longest "
            "life we looked at."
        ]
        if car:
            said.append("Changing when the car charges does lower the bill.")
    if missing:
        said.append(f"Not in this bill: {gaps}.")
    if disputed:
        said.append("The solar rules used here are in dispute.")
    if missing or disputed:
        if margin is None:
            said.append("As billed here, a battery doesn't lower the bill at all.")
        elif verdict == "no":
            said.append(
                f"The battery would have to save more than {_times(margin)} as much to pay."
            )
        else:
            # The smallest whole percent of the saving with which it still pays.
            left = 100 * margin.denominator // margin.numerator + 1
            said.append(f"It would still pay if it saved only {left}% as much.")
    return " ".join(said)


def _close(figures: Verdict, margin: Fraction, warranty: str) -> str:
    """How near the figures are to the other answer."""
    subject = "this offer" if warranty else "a battery"
    over = f" {warranty}" if warranty else ""
    if figures == "yes":
        # The smallest whole percent less at which it no longer pays.
        less = -(-100 * (margin.numerator - margin.denominator) // margin.numerator)
        return f"{subject} can pay{over}, but not if it saved {less}% less."
    more = f"more than {_times(margin)} as much" if margin >= Fraction(11, 10) else "a little more"
    it = "the battery" if warranty else "it"
    return f"{subject} doesn't pay{over}, but {it} would only have to save {more}."


def _times(margin: Fraction) -> str:
    """Rounded down, so that "more than" stays true."""
    if margin >= 10:
        return "10 times"
    whole, tenth = divmod(margin.numerator * 10 // margin.denominator, 10)
    return f"{whole}.{tenth} times" if tenth else f"{whole} times"


def _turning(
    span: Range,
    depends_on: list[str],
    turns: tuple[Turn, ...],
    missing: tuple[str, ...],
    disputed: bool,
) -> list[str]:
    others = [
        words
        for name, words in (
            ("cycles", "on how many full charges it is rated for"),
            ("interest", "on the interest rate"),
            ("reading", "on how the solar rules are read"),
        )
        if name in depends_on
    ]
    said = []
    if span.own:
        said = [
            f"It depends {_listed(others)}, whether this offer pays for itself over the "
            f"{_years(span.years[0])} of its warranty."
        ]
    elif turns:
        assumed = span.years[1] if span.longest_assumed else None
        said = ["It depends on the battery.", _clauses(turns, assumed)]
        if others:
            said.append(f"It also depends {_listed(others)}.")
    else:
        said = [f"It depends {_listed(others)}."]
    if disputed:
        said.append("The solar rules used here are in dispute.")
    if missing:
        said.append(f"{'Also not' if turns else 'Not'} in this bill: {_listed(missing)}.")
    return said


def _years(years: int) -> str:
    return f"{years} year{'s' if years > 1 else ''}"


def _clauses(turns: tuple[Turn, ...], assumed: int | None) -> str:
    said: list[str] = []
    for index, turn in enumerate(turns):
        lasts = f"if it lasts {turn.years if index else _years(turn.years)}"
        if turn.years == assumed:
            lasts += ", which no seller promises"
        short = bool(index) and turns[0].shape == "below" and turn.shape == "below"
        if short:
            said.append(f"below Rs {turn.rupees:,} {lasts}")
        elif turn.shape == "below":
            only = "only below" if index else "It pays only below"
            said.append(f"{only} Rs {turn.rupees:,} per kWh {lasts}")
        else:
            prices = (
                "at every price we looked at"
                if turn.shape == "every"
                else "at none of the prices we looked at"
            )
            said.append(f"{prices if index else f'It pays {prices}'} {lasts}")
    return f"{', and '.join(said)}."


def _listed(words: Sequence[str]) -> str:
    if len(words) < 2:
        return "".join(words)
    return f"{', '.join(words[:-1])} and {words[-1]}"
