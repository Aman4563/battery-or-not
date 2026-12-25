"""What a sentence says about a price or a lifetime has to hold for the bill as it is.

No bill here has the fuel surcharge in it. So a sentence may count on one only where it names it.
The numbers are read off each sentence here, and the sums behind them are done a second time, with
exact decimals. Every amount is made up, and so is every home.
"""

import random
import re
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from decimal import Decimal, getcontext
from functools import cache

import pytest

from batteryornot.answer import Option, Range, Results, answer
from batteryornot.bill import Home
from batteryornot.home import Battery, HomeYear
from batteryornot.offers import FILE, read_offers
from batteryornot.rules import CAR_LATER, DO_NOTHING, FILL_WHEN_CHEAP, SAVE_FOR_PEAK, STORE_SUN
from batteryornot.tariff import Highest, Missing, load
from batteryornot.yearly import yearly

getcontext().prec = 40
REAL = read_offers(FILE.read_text("utf-8")).range()
A_PAISA = Decimal("0.011")
"""Costs and savings are whole paise before they are compared, so a near tie may go either way."""

Pick = Callable[[Iterable[Decimal]], Decimal]


@dataclass(frozen=True)
class Case:
    """The results of a home at one surcharge, in rupees."""

    readings: Sequence[Results]
    span: Range
    size: int
    rate: int = 0
    """The surcharge and its duty, in ten-thousandths of a rupee a unit."""

    def saves(self, one: Results) -> list[tuple[Decimal, int]]:
        """What each run saves in a year, and what the battery gives for it."""

        def cost(option: Option) -> Decimal:
            units = Decimal(option.billed_wh) / 1000
            return Decimal(option.cost) / 100 + units * self.rate / 10_000

        least = min(cost(option) for option in one.without.values())
        # A battery may stay idle as well.
        return [(least - cost(run), run.discharged_wh) for run in one.battery] + [(Decimal(0), 0)]

    def costs(self, price: Decimal, years: int, cycles: int, interest: int, given: int) -> Decimal:
        life = min(Decimal(years), Decimal(cycles * self.size) / given) if given else Decimal(years)
        whole, rate = price * self.size / 1000, Decimal(interest) / 10_000
        return whole * rate / (1 - (1 + rate) ** -life) if rate else whole / life

    def spare(self, pick: Pick, price: Decimal, years: int, cycles: int, interest: int) -> Decimal:
        """How far the saving is over the cost, for the reading that `pick` takes."""
        return pick(
            max(
                saved - self.costs(price, years, cycles, interest, given)
                for saved, given in self.saves(one)
            )
            for one in self.readings
        )

    def ratios(self, one: Results, point: tuple[Decimal, int, int, int]) -> list[Decimal]:
        """For each run that saves anything, its cost for each rupee saved."""
        return [
            self.costs(*point, given) / saved
            for saved, given in self.saves(one)
            if saved >= A_PAISA
        ]


def number(text: str) -> int:
    return int(text.replace(",", ""))


def claims(said: str, case: Case) -> Counter[str]:
    """Hold each price and lifetime in these words against the sums above, and count them."""
    seen: Counter[str] = Counter()
    span = case.span
    low, high = (Decimal(end) / 100 for end in span.price)
    (few, many), (youngest, oldest), (least, most) = span.cycles, span.years, span.interest
    kindest, hardest = (low, oldest, many, least), (high, youngest, few, most)

    parts = re.split(r"Under the (?:one|reading) that helps (?:it|a battery) least, ", said)
    picks: tuple[Pick, Pick] = (max, min)
    for words, pick in zip(parts, picks, strict=False):

        def spare(price: Decimal, years: int, pick: Pick = pick) -> Decimal:
            return case.spare(pick, price, years, many, least)

        found = r"below Rs ([\d,]+) \(Rs ([\d,]+) per kWh(?: of its size)?\) if it lasts (\d+)"
        for whole, each, years in re.findall(found, words):
            price = Decimal(number(each))
            assert number(whole) == -(-number(each) * case.size // 100_000) * 100
            assert spare(price, int(years)) < A_PAISA
            assert spare(max(price - 100, low), int(years)) > -A_PAISA
            seen["price"] += 1
        for years in re.findall(r"at every price we looked at if it lasts (\d+)", words):
            assert spare(high, int(years)) > -A_PAISA
            seen["every price"] += 1
        for years in re.findall(
            r"at none (?:of the prices we looked at )?if it lasts (\d+)", words
        ):
            assert spare(low, int(years)) < A_PAISA
            seen["no price"] += 1
        if "at none of those prices" in words:
            assert spare(low, oldest) < A_PAISA
            seen["no price"] += 1
        if "at every price and lifetime we looked at, but not in every case" in words:
            assert spare(high, youngest) > -A_PAISA
            assert case.spare(min, *hardest) < A_PAISA
            seen["not in every case"] += 1
        elif "at every price and lifetime we looked at" in words:
            assert case.spare(min, *hardest) > -A_PAISA
            seen["everywhere"] += 1
        if "even at the lowest price and longest life we looked at" in words:
            assert case.spare(max, *kindest) < A_PAISA
            seen["nowhere"] += 1

    if span.own and "saves nothing" not in said:
        pays, everywhere = case.spare(max, *kindest), case.spare(min, *hardest)
        if re.search(r"offer pays over|but not in every case", said):
            assert pays > -A_PAISA
            assert everywhere < A_PAISA
            seen["offer, it depends"] += 1
        elif "doesn't pay" in said:
            assert pays < A_PAISA
            seen["offer, no"] += 1
        else:
            assert "can pay" in said
            assert everywhere > -A_PAISA
            seen["offer, yes"] += 1

    def lasts(years: str, interest: int) -> None:
        """A visitor's offer pays after that many years and not one year earlier."""
        assert case.spare(max, low, int(years), many, interest) > -A_PAISA
        assert case.spare(max, low, int(years) - 1, many, interest) < A_PAISA

    if found := re.search(r"would have to last (\d+) years?(?: without interest, or (\d+))?", said):
        lasts(found[1], least)
        if found[2]:
            lasts(found[2], most)
        seen["would have to last"] += 1
    if "without interest; with a loan" in said:
        assert case.spare(max, low, 25, many, most) < A_PAISA
        seen["never with a loan"] += 1
    if re.search(r"even if it lasted 25 years|charges.* used up before it paid", said):
        assert case.spare(max, low, 25, many, least) < A_PAISA
        seen["never"] += 1

    # How many times as much the closest run would have to save. A paisa is rounded away in both.
    needed = min((r for one in case.readings for r in case.ratios(one, kindest)), default=None)
    off = Decimal("0.002")
    if "to save a little more" in said:
        assert needed
        assert 1 - off < needed < Decimal("1.1") + off
        seen["close no"] += 1
    if found := re.search(r"have to save more than ([\d.]+) times as much", said):
        times = Decimal(found[1])
        assert needed
        assert times - off < needed
        assert needed < times + Decimal("0.1") + off or times == 10
        seen["close no"] += 1
    if "saves nothing" in said:
        assert needed is None
        seen["saves nothing"] += 1
    if found := re.search(r"but not if it saved (\d+)% less", said):
        room = min(1 / min(case.ratios(one, hardest)) for one in case.readings)
        less = Decimal(found[1]) / 100
        assert room * (1 - less) < 1 + off
        assert room * (1 - less + Decimal("0.01")) > 1 - off
        seen["close yes"] += 1
    return seen


HIGHEST = re.compile(
    r"[Aa]t (?:a fuel surcharge of )?Rs [\d.]+ a unit, the highest that we found in an official "
    r"text, "
)
CAR = re.compile(r" Charging the car at another time saves at least Rs ([\d,]+) a year, [^.]*\.")


def as_billed(one: Results) -> Results:
    """The same results with nothing known about a surcharge."""
    return replace(one, missing=tuple(gap for gap in one.missing if not gap.highest))


def held(readings: Sequence[Results], span: Range, size: int) -> tuple[Counter[str], Counter[str]]:
    """Ask, and check all that is said. What was seen is counted: without the name of the surcharge,
    and with it.
    """
    found = answer(readings, span, size)
    here = Case(readings, span, size)
    (fuel,) = (gap.highest for gap in readings[0].missing if gap.highest)
    assert fuel
    there = replace(here, rate=fuel.with_duty)
    named = "surcharge" in found.sentence
    assert named == ("surcharge" in found.depends_on)
    if named:
        before, after = HIGHEST.split(found.sentence)
        both = before.endswith("Without it and ")
        assert both or re.search(r"Without it, |As billed here, ", before)
        return Counter(), claims(after if both else before, here) + claims(after, there)

    # Without its name nothing may be said that the bill as it is does not say as well. What moving
    # the car saves is told as "at least", so it may be less.
    bill = answer([as_billed(one) for one in readings], span, size)
    assert CAR.sub("", found.sentence) == CAR.sub("", bill.sentence)
    if car := CAR.search(found.sentence):
        alone = CAR.search(bill.sentence)
        assert alone
        assert number(car[1]) <= number(alone[1])
    assert (found.verdict, found.turns, found.named) == (bill.verdict, bill.turns, bill.named)
    assert found.turns_at_highest == ()
    return claims(found.sentence, here), Counter()


def gap(plain: str, highest: Highest | None = None) -> Missing:
    return Missing(
        item=plain,
        plain=plain,
        highest=highest,
        about="other",
        why="not found",
        could_change_answer=True,
        searched_on="2026-12-23",  # type: ignore[arg-type]
    )


def surcharge(rate: str, duty: str | None) -> Missing:
    cite = ({"source": "nowhere", "page": None, "where": "invented"},)
    return gap("the fuel surcharge", Highest(rate=rate, duty=duty, when="once", cite=cite))  # type: ignore[arg-type]


def random_case(rng: random.Random) -> tuple[list[Results], Range, int]:
    size = rng.choice((3000, 5000, 5120, 10_000))
    span = replace(REAL, interest=rng.choice((REAL.interest, (0, 0))))
    if rng.random() < 0.45:
        per_kwh = rng.randrange(8000, 30_000)
        rupees, kwh = per_kwh * size // 1000, f"{size // 1000}.{size % 1000:03}"
        span = span.offer(rupees, kwh, rng.randrange(1, 16), rng.choice((None, 4000)))
    fuel = surcharge(f"{rng.randrange(1, 300) / 100:.2f}", rng.choice((None, "0", "0.3")))
    missing = (gap("a tax"), fuel) if rng.random() < 0.5 else (fuel,)
    base, units = rng.randrange(2_000_000, 9_000_000), 8_000_000
    # Often nothing, some units more as without solar, or many less as with it.
    moved = rng.choice(((0, 1), (-300_000, 1), (-300_000, 3_000_000), (-3_000_000, 3_000_000)))
    typical = rng.randrange(-500, 32_000) * size // 5000 * 100
    readings = []
    for n in range(rng.choice((1, 1, 2, 3))):
        without = {
            "do nothing": Option(base, units),
            "charge the car later": Option(
                base - rng.choice((0, 0, rng.randrange(-90_000, 400_000))),
                units - rng.choice((0, rng.randrange(-200_000, 200_000))),
            ),
        }
        least = min(option.cost for option in without.values())
        battery = tuple(
            Option(
                least - int(typical * rng.uniform(0.7, 1)),
                units - rng.randrange(*moved),
                rng.choice((0, size * 365, rng.randrange(size * 500))),
            )
            for _ in range(rng.choice((1, 2, 4)))
        )
        readings.append(Results(str(n), without, battery, missing, disputed=rng.random() < 0.2))
    return readings, span, size


UNNAMED = (
    "price",
    "every price",
    "no price",
    "not in every case",
    "everywhere",
    "nowhere",
    "offer, it depends",
    "offer, no",
    "offer, yes",
    "would have to last",
    "never with a loan",
    "never",
    "close no",
    "close yes",
)
NAMED = (*UNNAMED, "saves nothing")


def test_every_number_in_many_random_answers_holds() -> None:
    rng = random.Random(1)
    without_name: Counter[str] = Counter()
    with_name: Counter[str] = Counter()
    for _ in range(4000):
        first, second = held(*random_case(rng))
        without_name += first
        with_name += second
    # Every kind of sentence came up.
    assert all(without_name[kind] >= 20 for kind in UNNAMED), without_name
    assert all(with_name[kind] >= 2 for kind in NAMED), with_name


START = datetime(2026, 4, 1)
WHEN = [START + timedelta(hours=k) for k in range(365 * 24)]
SIZE = 5000


def year_of(load_w: int, sun_w: int) -> HomeYear:
    """The same use in every hour, and the same sun for each kW from 9:00 to 17:00."""
    sun = tuple(sun_w if 9 <= at.hour < 17 else 0 for at in WHEN)
    use = (load_w,) * len(WHEN)
    return HomeYear("made up", START, 60, use, sun, (), (True,) * len(WHEN), ("everything",))


HOMES = [("bihar", 500, sun) for sun in (200, 230, 260, 300, 340, 380)] + [
    ("kerala", use, sun) for use in (250, 350) for sun in (300, 400, 600)
]


@cache
def worked_out(state: str, use: int, sun: int) -> tuple[Results, ...]:
    """A battery lowers the units billed in these homes, which have sun: in Bihar, while left-over
    units only cancel off-peak ones, and in Kerala on net billing.
    """
    size = Battery(SIZE, 2500)
    if state == "bihar":
        home = Home("single_phase", 5000, 3000, "bihar-2018-same-zone", on_time_of_day=True)
        evening = replace(SAVE_FOR_PEAK, give=(17 * 60, 23 * 60))
        runs = [DO_NOTHING, CAR_LATER, STORE_SUN, evening, replace(FILL_WHEN_CHEAP, car_from=None)]
        return yearly(home, size, load("bihar-ds2"), year_of(use, sun), runs)
    home = Home("single_phase", 3000, 2000, "kerala-2025-net-billing", fixed_per_kw=True)
    runs = [DO_NOTHING, CAR_LATER, STORE_SUN]
    return yearly(home, size, load("kerala-lt1"), year_of(use, sun), runs)


@pytest.mark.parametrize(("state", "use", "sun"), HOMES)
def test_every_number_said_to_a_home_with_sun_holds(state: str, use: int, sun: int) -> None:
    """For the range of offers, and for one offer after another."""
    readings = worked_out(state, use, sun)
    assert any(
        run.billed_wh < min(option.billed_wh for option in one.without.values())
        for one in readings
        for run in one.battery
    )
    offers = [REAL.offer(rupees, "5", years) for rupees in (30_000, 70_000) for years in (5, 10)]
    counted = sum(
        (sum(held(readings, span, SIZE), Counter()) for span in (REAL, *offers)), Counter()
    )
    assert counted.total() >= 5
