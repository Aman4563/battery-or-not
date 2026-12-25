"""Turn the yearly costs of every option into a sentence on whether a battery pays.

A battery costs its price spread over the years that it lasts, with interest. It lasts until its
years or its full cycles are used up, whichever comes first. What it saves is the difference in the
yearly costs without wear, so that nothing counts twice. At each price and lifetime, the run that is
kindest to the battery counts. So, for the range of prices and lives that sellers give, a "no"
means: not even in its kindest case.
"""

import functools
import itertools
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from fractions import Fraction
from typing import Literal

from batteryornot.bill import rounded
from batteryornot.rules import DO_NOTHING
from batteryornot.tariff import Missing, parse_rate

Verdict = Literal["yes", "no", "depends"]
Shape = Literal["never", "below", "every"]

ENOUGH = Fraction(2)
"""How large the margin has to be for an answer to stand while a rule is in dispute, or while the
bill leaves out an item that has no margin of its own.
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
        for (low, high), least in zip(self.axes(), (1, 1, 1, 0), strict=True):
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
    rules: str | None = None
    """What this reading stands on, in everyday words, where the sentence has to say it."""
    left_out: str | None = None
    """A way of these rules that isn't worked out, as a whole sentence."""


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
    """All that the bill leaves out and could change the answer, for a page to list."""
    named: tuple[str, ...]
    """Those of them that the sentence names, because they could turn it."""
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

    A full cycle is the capacity given out once.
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
    if span.capacity_wh not in (None, capacity_wh):
        raise ValueError("the offer is for another size than the one that was run")

    results = [replace(one, battery=_unbeaten(one.battery)) for one in results]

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

    gaps = {
        gap.plain: ENOUGH if gap.margin is None else Fraction(gap.margin)
        for one in results
        for gap in one.missing
        if gap.plain is not None
    }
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

    depends_on: tuple[str, ...] = ()
    named: tuple[str, ...] = ()
    turns: tuple[Turn, ...] = ()
    other: tuple[Turn, ...] = ()
    if figures == "depends":
        depends_on = _deciders(results, span, capacity_wh)
        # There is no margin to keep here. A small item is left to the page.
        named = tuple(plain for plain, needs in gaps.items() if needs >= ENOUGH)
        if not span.own:
            turns = _turns(results, span, capacity_wh, max)
            if "reading" in depends_on:
                other = _turns(results, span, capacity_wh, min)
    elif margin is not None:
        named = tuple(plain for plain, needs in gaps.items() if margin < needs)
        depends_on = ("dispute",) * (disputed and margin < ENOUGH) + ("missing",) * bool(named)

    verdict: Verdict = "depends" if depends_on else figures
    car = min(one.without[DO_NOTHING.name] - min(one.without.values()) for one in results)
    lasting = ""
    if span.own and figures == "no":
        lasting = _lasting(results, span, capacity_wh)

    rules = tuple(dict.fromkeys(one.rules for one in results if one.rules))
    # Where the rules are named, a dispute about them is said there and not twice.
    aside = disputed and not rules
    said = []
    if figures == "depends":
        said += _turning(span, capacity_wh, depends_on, turns, other)
        if aside:
            said.append("The solar rules used here are in dispute.")
        if named:
            said.append(f"{'Also not' if turns else 'Not'} in this bill: {_listed(named)}.")
    elif verdict == "depends":
        assert margin is not None  # noqa: S101
        what = ["on solar rules that are in dispute"] if "dispute" in depends_on else []
        if named:
            what.append(f"on what isn't in this bill: {_listed(named)}")
        close = _close(span, capacity_wh, figures, margin)
        said.append(f"It depends {' and '.join(what)}. As billed here, {close}")
    else:
        said.append(_plain(span, capacity_wh, figures))
        if aside:
            said.append("The solar rules used here are in dispute.")
    if lasting:
        said.append(lasting)
    if figures != "no":
        said.append(
            "That takes its price as the whole cost, and all of its stated size as usable."
            if span.own
            else "That leaves out installation and an inverter, and counts the whole stated size "
            "as usable."
        )
    if car >= CAR_NAMED:
        rupees = car // 10_000 * 100
        said.append(
            f"Charging the car at another time saves at least Rs {rupees:,} a year, battery or not."
        )
    if rules:
        dispute = ", which are in dispute" if disputed else ""
        said.append(f"This is worked out under {_listed(rules)}{dispute}.")
    said += dict.fromkeys(one.left_out for one in results if one.left_out)
    sentence = " ".join(said)
    if simulated:
        sentence = f"With simulated {' and '.join(simulated)}: {sentence[0].lower()}{sentence[1:]}"
    return Answer(verdict, figures, depends_on, margin, turns, tuple(gaps), named, sentence)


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


def _unbeaten(runs: Sequence[BatteryRun]) -> tuple[BatteryRun, ...]:
    """The runs that can matter. One that costs no less than another and gives out no less saves no
    more and wears the battery no less, so it is never the kindest.
    """
    kept: list[BatteryRun] = []
    for run in sorted(runs, key=lambda run: (run.cost, run.discharged_wh)):
        if not kept or run.discharged_wh < kept[-1].discharged_wh:
            kept.append(run)
    return tuple(kept)


def _price(one: Results, capacity_wh: int, years: int, cycles: int, rate: int) -> Fraction:
    """The price for each kWh, in paise, at which the kindest run breaks even."""
    without = min(one.without.values())
    return max(
        (without - run.cost) / yearly_cost(1, capacity_wh, years, cycles, rate, run.discharged_wh)
        for run in one.battery
    )


def _deciders(results: Sequence[Results], span: Range, capacity_wh: int) -> tuple[str, ...]:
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
        for one in results
        for run in one.battery
        for step in (0, 1)
    }
    cycles = sorted({fewest, most} | {c for c in used_up if fewest < c < most})
    least, top = span.interest
    rates = sorted({least + (top - least) * step // 4 for step in range(5)})

    @functools.cache
    def cut_of(n: int, year: int, cycle: int, rate: int) -> int:
        one = results[n]
        value = _price(one, capacity_wh, year, cycle, rate)
        return min(max(-(-value.numerator // value.denominator), low), high + 1)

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
        for n, year in itertools.product(range(len(results)), years):
            for axis, others in ((3, span.cycles), (2, span.interest)):
                for other in others:
                    key = [year, other, 0] if axis == 3 else [year, 0, other]
                    for place in turning_places(n, (key[0], key[1], key[2]), axis):
                        key[axis - 1] = place
                        yield n, key[0], key[1], key[2]

    def between_readings() -> bool:
        """Whether the readings differ somewhere between the steps of the table."""
        return any(
            len({cut_of(m, year, cycle, rate) for m in range(len(results))}) > 1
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
        for n in range(len(results))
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
            else any(narrow(name, n) for n in range(len(results)))
        ):
            found.append(name)
    return tuple(found)


def _turns(
    results: Sequence[Results],
    span: Range,
    capacity_wh: int,
    pick: Callable[[Iterable[Fraction]], Fraction],
) -> tuple[Turn, ...]:
    """At both ends of the lifetime, the price below which a battery can pay: for the kindest
    reading where `pick` is max, and for the least kind where it is min.
    """
    found = []
    for years in dict.fromkeys(span.years):
        value = pick(
            _price(one, capacity_wh, years, span.cycles[1], span.interest[0]) for one in results
        )
        if value <= span.price[0]:
            found.append(Turn(years, "never", None))
        elif value > span.price[1]:
            found.append(Turn(years, "every", None))
        else:
            hundreds = -(-value.numerator // (value.denominator * 100 * 100))
            found.append(Turn(years, "below", hundreds * 100))
    return tuple(found)


def _lasting(results: Sequence[Results], span: Range, capacity_wh: int) -> str:
    """How long a visitor's offer would have to last to pay, counting its most rated charges.

    The charges can end a battery's life before its years do. Then no length of life helps.
    """
    fewest, most = span.cycles

    def first(rate: int, charges_run_out: bool) -> int | None:
        for years in range(span.years[0] + 1, OFFER_YEARS + 1):
            for one in results:
                if not charges_run_out:
                    one = replace(
                        one, battery=[replace(run, discharged_wh=0) for run in one.battery]
                    )
                if _price(one, capacity_wh, years, most, rate) > span.price[0]:
                    return years
        return None

    least, top = span.interest
    without, with_loan = first(least, True), first(top, True)
    whose = ", the most that sellers claim," if fewest < most else ""
    spent = f"its {most:,} charges{whose} would be used up"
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


def _size(capacity_wh: int) -> str:
    return f"{capacity_wh / 1000:g} kWh"


def _a_battery(capacity_wh: int) -> str:
    size = _size(capacity_wh)
    whole = size.split()[0].split(".")[0]
    article = "an" if whole.startswith("8") or whole in ("11", "18") else "a"
    return f"{article} {size} battery"


def _subject(span: Range, capacity_wh: int) -> str:
    return f"this {_size(capacity_wh)} offer" if span.own else _a_battery(capacity_wh)


def _percent(rate: int) -> str:
    return f"{rate / 100:g}%"


def _plain(span: Range, capacity_wh: int, figures: Verdict) -> str:
    """A yes or a no that stands."""
    loan = ""
    if figures == "yes" and span.interest[1]:
        loan = f", also with a loan at up to {_percent(span.interest[1])}"
    if span.own:
        over = f"Over the {_years(span.years[0])} of its warranty"
        pays = "can pay" if figures == "yes" else "doesn't pay"
        start = "Yes" if figures == "yes" else "No"
        return f"{start}. {over}, {_subject(span, capacity_wh)} {pays} for itself here{loan}."
    battery = _a_battery(capacity_wh).capitalize().replace("kwh", "kWh")
    if figures == "yes":
        return (
            f"Yes. {battery} can pay for itself here, at every price and lifetime we looked "
            f"at{loan}."
        )
    return (
        f"No. {battery} doesn't pay for itself here, even at the lowest price and longest life we "
        "looked at."
    )


def _close(span: Range, capacity_wh: int, figures: Verdict, margin: Fraction) -> str:
    """How near the figures are to the other answer."""
    subject = _subject(span, capacity_wh)
    over = f" over the {_years(span.years[0])} of its warranty" if span.own else ""
    if figures == "yes":
        # The smallest whole percent less at which it no longer pays.
        less = -(-100 * (margin.numerator - margin.denominator) // margin.numerator)
        return f"{subject} can pay{over}, but not if it saved {less}% less."
    more = f"more than {_times(margin)} as much" if margin >= Fraction(11, 10) else "a little more"
    it = "the battery" if span.own else "it"
    return f"{subject} doesn't pay{over}, but {it} would only have to save {more}."


def _times(margin: Fraction) -> str:
    """Rounded down, so that "more than" stays true."""
    if margin >= 10:
        return "10 times"
    whole, tenth = divmod(margin.numerator * 10 // margin.denominator, 10)
    return f"{whole}.{tenth} times" if tenth else f"{whole} times"


LEAST_KIND = "the reading that helps a battery least"


def _turning(
    span: Range,
    capacity_wh: int,
    depends_on: tuple[str, ...],
    turns: tuple[Turn, ...],
    other: tuple[Turn, ...],
) -> list[str]:
    others = [
        words
        for name, words in (
            ("cycles", "on how many charges it is good for"),
            ("interest", "on the interest rate"),
            ("reading", "on how the solar rules are read"),
        )
        if name in depends_on
    ]
    if span.own:
        return [
            f"Whether {_subject(span, capacity_wh)} pays over the {_years(span.years[0])} of its "
            f"warranty depends {_listed(others)}."
        ]
    assumed = span.years[1] if span.longest_assumed else None
    battery = _a_battery(capacity_wh).capitalize().replace("kwh", "kWh")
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
                f"{also}. The prices above are for the reading that helps a battery most. Under "
                f"the one that helps it least, {_clauses(other, None, 'it')}"
            )
        else:
            said.append(f"{also}.")
    return said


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
        if turn.shape == "below":
            if before == "below":
                said.append(f"below Rs {turn.rupees:,} {lasts}")
                continue
            unit = "" if priced else " per kWh of its size"
            priced = True
            only = "only below" if index else "pays only below"
            said.append(f"{start}{only} Rs {turn.rupees:,}{unit} {lasts}")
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
