"""Turn the yearly costs of every option into one sentence: a battery pays, it does not, or it
depends.

It is given the costs. It does not turn a battery's price and lifetime into a yearly amount: whoever
works out the costs does that, and has to say how.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from batteryornot.rules import DO_NOTHING
from batteryornot.tariff import Missing

Verdict = Literal["yes", "no", "depends"]
Along = Literal["price", "life"]
Grid = Sequence[Sequence[int]]
"""Yearly cost in paise, by price and then by lifetime, in the order of the range."""


@dataclass(frozen=True)
class Results:
    """Every option under one way to read the rules.

    Each option is one fixed way to run the home, and its cost is for one year.
    """

    reading: str
    without: Mapping[str, int]
    """The options without a battery, in paise. Moving the car's charge has to be among them."""
    battery: Mapping[str, Grid]
    """The options with a battery, with its price counted in."""
    missing: tuple[Missing, ...] = ()
    """What the bill leaves out for this home."""
    scheme: str | None = None
    disputed: bool = False
    """Whether sources disagree on whether the solar rules of this reading are in force."""


@dataclass(frozen=True)
class Turn:
    """Two neighbouring values of the range with a different answer at each."""

    reading: str
    along: Along
    at: int
    """The other value: the lifetime for a turn in price, and the price for one in lifetime."""
    low: int
    high: int


@dataclass(frozen=True)
class Answer:
    verdict: Verdict
    figures: Verdict
    """What the costs say on their own. It is not the answer while something is open."""
    depends_on: tuple[str, ...]
    """Any of "price", "life", "reading", "dispute" and "missing"."""
    turns: tuple[Turn, ...]
    missing: tuple[str, ...]
    """What the bill leaves out and could change the answer."""
    sentence: str


def answer(
    results: Sequence[Results],
    *,
    prices: Sequence[int],
    lives: Sequence[int],
    contract_w: int,
    life_unit: str = "years",
    simulated: Sequence[str] = (),
) -> Answer:
    """Prices are in paise. A battery pays where the cheapest option with one costs less than the
    cheapest without one. Every price and lifetime of the range is looked at, under every reading.
    """
    _check(results, prices, lives)
    pays = [
        [
            [
                min(grid[i][j] for grid in one.battery.values()) < min(one.without.values())
                for j in range(len(lives))
            ]
            for i in range(len(prices))
        ]
        for one in results
    ]
    every = [value for table in pays for row in table for value in row]
    figures: Verdict = "yes" if all(every) else "depends" if any(every) else "no"

    turns = []
    for one, table in zip(results, pays, strict=True):
        for j, life in enumerate(lives):
            for i in range(len(prices) - 1):
                if table[i][j] != table[i + 1][j]:
                    turns.append(Turn(one.reading, "price", life, prices[i], prices[i + 1]))
        for i, price in enumerate(prices):
            for j in range(len(lives) - 1):
                if table[i][j] != table[i][j + 1]:
                    turns.append(Turn(one.reading, "life", price, lives[j], lives[j + 1]))

    missing = tuple(
        dict.fromkeys(
            gap.item
            for one in results
            for gap in one.missing
            if gap.could_change_answer and contract_w > (gap.above_load_kw or 0) * 1000
        )
    )
    depends_on: list[str] = [
        along for along in ("price", "life") if any(turn.along == along for turn in turns)
    ]
    if any(table != pays[0] for table in pays):
        depends_on.append("reading")
    # A rule in dispute needs a second set of rules beside it. A home on net billing has none.
    if any(one.disputed for one in results) and len({one.scheme for one in results}) == 1:
        depends_on.append("dispute")
    if missing:
        depends_on.append("missing")

    verdict: Verdict = "depends" if depends_on else figures
    if verdict == "yes":
        sentence = (
            "Yes, a home battery pays for itself on this tariff at every battery price and "
            "lifetime checked."
        )
    elif verdict == "no":
        sentence = (
            "No, a home battery does not pay for itself on this tariff at any battery price or "
            "lifetime checked"
        )
        car = all(min(one.without.values()) < one.without[DO_NOTHING.name] for one in results)
        sentence += ", but changing how the car charges does lower the cost." if car else "."
    else:
        others = {"price": lives, "life": prices}
        points = [
            _point(along, turns, len(results), len(others[along]), life_unit)
            for along in ("price", "life")
            if along in depends_on
        ]
        sentence = _depends(depends_on, "; ".join(points), missing)
    if simulated:
        sentence = f"With simulated {' and '.join(simulated)}: {sentence[0].lower()}{sentence[1:]}"
    return Answer(verdict, figures, tuple(depends_on), tuple(turns), missing, sentence)


def _check(results: Sequence[Results], prices: Sequence[int], lives: Sequence[int]) -> None:
    if not prices or not lives:
        raise ValueError("at least one price and one lifetime are needed")
    for values in (prices, lives):
        if list(values) != sorted(set(values)):
            raise ValueError("the values of a range must rise")
    if not results:
        raise ValueError("there are no results")
    first = results[0]
    for one in results:
        if set(one.without) != set(first.without) or set(one.battery) != set(first.battery):
            raise ValueError("every reading needs the same options")
        if not set(one.without) - {DO_NOTHING.name} or DO_NOTHING.name not in one.without:
            raise ValueError("a battery is compared with more than doing nothing")
        if not one.battery:
            raise ValueError("no option with a battery")
        for grid in one.battery.values():
            if len(grid) != len(prices) or any(len(row) != len(lives) for row in grid):
                raise ValueError("a cost is needed at every price and lifetime")


def _point(along: str, turns: list[Turn], readings: int, others: int, life_unit: str) -> str:
    """Where the answer turns with the price or the lifetime. One point is given for the whole range
    only if the answer changes there, once, at every value of the other and under every reading.
    Otherwise the point is given for one value, and the sentence says so.
    """
    found: dict[tuple[str, int], list[tuple[int, int]]] = {}
    for turn in turns:
        if turn.along == along:
            found.setdefault((turn.reading, turn.at), []).append((turn.low, turn.high))

    def between(low: int, high: int) -> str:
        if along == "price":
            return f"between {_rupees(low)} and {_rupees(high)}"
        return f"between {low} and {high} {life_unit}"

    spans = list(found.values())
    if (
        len(spans) == readings * others
        and len(spans[0]) == 1
        and all(one == spans[0] for one in spans)
    ):
        return f"the turning point is {between(*spans[0][0])}"
    single = sorted((key for key, span in found.items() if len(span) == 1), key=lambda k: k[1])
    reading, at = single[len(single) // 2] if single else next(iter(found))
    where = (
        f"at a lifetime of {at} {life_unit}" if along == "price" else f"at a price of {_rupees(at)}"
    )
    if not single:
        span = found[reading, at]
        return f"{where} the answer changes more than once {between(span[0][0], span[-1][1])}"
    here = [span for (_, value), span in found.items() if value == at]
    # Another reading may not turn here, or not at the same place.
    if len(here) < readings or any(span != here[0] for span in here):
        where = f"under one way to read the rules {where}"
    return (
        f"{where} the turning point is {between(*found[reading, at][0])}, and it differs elsewhere "
        "in the range"
    )


def _depends(depends_on: list[str], point: str, missing: tuple[str, ...]) -> str:
    parts = []
    varies = [along for along in ("price", "life") if along in depends_on]
    if varies:
        words = " and ".join({"price": "price", "life": "lifetime"}[along] for along in varies)
        parts.append((f"the battery's {words}", point))
    if "reading" in depends_on:
        parts.append(("how the solar rules are read", ""))
    if "dispute" in depends_on:
        parts.append(("solar rules that are in dispute", ""))
    if missing:
        parts.append((f"what the bill leaves out: {'; '.join(missing)}", ""))

    if len(parts) == 1:
        what, point = parts[0]
        return f"It depends on {what}{f': {point}' if point else ''}."
    said = []
    for what, point in parts:
        if point and missing:
            point = f"in the bills as they are, {point}"
        said.append(f"{what} ({point})" if point else what)
    return f"It depends on {', and on '.join(said)}."


def _rupees(paise: int) -> str:
    return f"Rs {paise // 100:,}" if paise % 100 == 0 else f"Rs {paise / 100:,.2f}"
