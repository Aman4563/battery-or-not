"""The one sentence about a battery. Every amount and offer here is invented to reach a case."""

import random
import re
import time
from dataclasses import replace
from decimal import Decimal, getcontext
from fractions import Fraction
from typing import Any

import pytest

from batteryornot.answer import (
    Answer,
    Contract,
    Option,
    Range,
    Results,
    answer,
    yearly_cost,
)
from batteryornot.bill import rounded
from batteryornot.home import SIMULATED
from batteryornot.tariff import Highest, Missing

CAPACITY = 5000
# Rs 20,000 to 30,000 a kWh, 10 to 15 years, far more cycles than are used, no interest.
# For 5 kWh that is from 100,000 / 15 = 6,666.67 to 150,000 / 10 = 15,000 rupees a year.
SPAN = Range((2_000_000, 3_000_000), (10, 15), (100_000, 100_000), (0, 0))
BASE = 3_000_000  # paise a year without a battery


def gap(plain: str, highest: Highest | None = None) -> Missing:
    return Missing(
        item=plain.title(),
        plain=plain,
        highest=highest,
        about="other",
        why="not found",
        could_change_answer=True,
        searched_on="2026-12-23",  # type: ignore[arg-type]
    )


def surcharge(rate: str, duty: str | None = "0") -> Missing:
    """An item with a highest rate, in rupees for each unit."""
    cite = ({"source": "nowhere", "page": None, "where": "invented"},)
    return gap("the fuel surcharge", Highest(rate=rate, duty=duty, when="once", cite=cite))  # type: ignore[arg-type]


def results(
    rupees_saved: int,
    reading: str = "one",
    missing: tuple[Missing, ...] = (),
    *,
    discharged_wh: int = 0,
    car_later: int = BASE,
    scheme: str | None = None,
    disputed: bool = False,
    rules: str | None = None,
    left_out: str | None = None,
) -> Results:
    without = {"do nothing": Option(BASE, 0), "charge the car later": Option(car_later, 0)}
    run = Option(min(BASE, car_later) - rupees_saved * 100, 0, discharged_wh)
    return Results(reading, without, (run,), missing, scheme, disputed, rules, left_out)


def ask(*readings: Results, span: Range = SPAN, capacity: int = CAPACITY, **more: Any) -> Answer:
    return answer(readings, span, capacity, **more)


CAVEAT = (
    " That leaves out installation and an inverter, and counts the whole stated size as usable."
)
TAKEN = " That takes its price as the whole cost, and all of its stated size as usable."
YES = "Yes. A 5 kWh battery can pay for itself here, at every price and lifetime we looked at."
NO = (
    "No. A 5 kWh battery doesn't pay for itself here, even at the lowest price and longest life "
    "we looked at."
)
# The same shape as the range of real offers, typed here so that new offers change no case.
REAL = Range((1_308_600, 2_207_000), (5, 15), (3000, 6000), (0, 865))


def test_a_battery_costs_its_price_spread_over_its_years() -> None:
    assert yearly_cost(2_000_000, CAPACITY, years=10, cycles=6000, rate=0) == 1_000_000


def test_it_lasts_until_its_years_or_its_cycles_are_used_up() -> None:
    def cost(discharged_wh: int) -> int:
        return yearly_cost(2_000_000, CAPACITY, 10, 3000, 0, discharged_wh)

    # 300 full cycles a year use up 3,000 in exactly the 10 years. 600 use them up in 5.
    assert cost(1_500_000) == cost(0) == 1_000_000
    assert cost(3_000_000) == 2_000_000
    assert cost(1_505_000) == round(Fraction(1_000_000) * Fraction(301, 300)) == 1_003_333


def test_interest_is_an_annuity() -> None:
    # Rs 100,000 over 10 years at 10%: 100,000 x 0.1 / (1 - 1.1**-10) = 16,274.54 a year.
    assert yearly_cost(2_000_000, CAPACITY, 10, 6000, 1000) == 1_627_454
    assert abs(yearly_cost(2_000_000, CAPACITY, 10, 6000, 1) - 1_000_000) < 600


def test_the_yearly_cost_is_whole_paise_and_half_a_paisa_goes_up() -> None:
    # 1 kWh over 10 years: a tenth of the price in paise.
    costs = [yearly_cost(price, 1000, 10, 6000, 0) for price in (0, 4, 5, 14, 15)]
    assert costs == [0, 0, 1, 1, 2]
    assert all(type(cost) is int for cost in costs)


def test_the_annuity_is_right_to_the_paisa() -> None:
    """Against fifty digits, at lives that end with the years and lives that end with the cycles."""
    getcontext().prec = 50
    rng = random.Random(5)
    for _ in range(3000):
        price, rate = rng.randrange(10_000, 20_000_000), rng.randrange(1, 4001)
        years, cycles = rng.randrange(1, 26), rng.randrange(1, 10_000)
        given = rng.randrange(1, 10_000_000)
        life = min(Decimal(years), Decimal(cycles * CAPACITY) / given)
        interest = Decimal(rate) / 10_000
        cost = Decimal(price * CAPACITY) / 1000 * interest / (1 - (1 + interest) ** -life)
        found = yearly_cost(price, CAPACITY, years, cycles, rate, given)
        # A true cost of exactly half a paisa may go either way.
        assert abs(found - cost) < Decimal("0.500001")


def test_yes_at_every_price_and_life() -> None:
    found = ask(results(15_001))
    assert (found.verdict, found.figures, found.depends_on, found.turns) == ("yes", "yes", (), ())
    assert found.sentence == YES + CAVEAT


def test_a_yes_names_the_interest_that_it_holds_up_to() -> None:
    found = ask(results(30_000), span=replace(SPAN, interest=(0, 865)))
    assert found.sentence == YES[:-1] + ", also with a loan at up to 8.65%." + CAVEAT


@pytest.mark.parametrize(
    ("capacity", "said"),
    [
        (2560, "A 2.56 kWh"),
        (5120, "A 5.12 kWh"),
        (8000, "An 8 kWh"),
        (11_000, "An 11 kWh"),
        (100_000, "A 100 kWh"),
        (1_234_567, "A 1234.567 kWh"),
    ],
)
def test_the_size_stands_in_the_sentence(capacity: int, said: str) -> None:
    for saves in (100_000, 100):
        assert f"{said} battery" in ask(results(saves), capacity=capacity).sentence


def test_a_tie_does_not_pay_and_an_idle_battery_still_costs() -> None:
    assert ask(results(15_000)).verdict == "depends"
    assert ask(results(0, discharged_wh=0)).verdict == "no"
    # The cheapest yearly cost is 20,000 x 5 / 15 = 6,666.67 rupees.
    assert ask(results(6666)).verdict == "no"
    assert ask(results(6667)).verdict == "depends"


def test_no() -> None:
    found = ask(results(100))
    assert (found.verdict, found.turns) == ("no", ())
    assert found.sentence == NO


def test_the_run_that_is_kindest_to_the_battery_counts_at_each_point() -> None:
    """One run saves more but wears the battery out sooner."""
    hard = Option(BASE - 2_000_000, 0, 4_500_000)  # Rs 20,000, 900 cycles a year
    soft = Option(BASE - 1_550_000, 0, 500_000)  # Rs 15,500, 100 cycles a year
    without = {"do nothing": Option(BASE, 0), "charge the car later": Option(BASE, 0)}
    span = Range((3_000_000, 3_000_000), (10, 10), (3000, 9000), (0, 0))
    # With 3,000 cycles the hard run lasts 3.3 years and costs 45,000: only the soft one pays.
    for runs, expected in (((hard,), "depends"), ((hard, soft), "yes")):
        assert ask(Results("one", without, runs), span=span).verdict == expected


@pytest.mark.parametrize(("saved", "named"), [(49_999, False), (50_000, True), (123_456, True)])
def test_what_charging_the_car_later_saves_is_named_from_rs_500(saved: int, named: bool) -> None:
    for saves, start in ((100, NO), (40_000, YES + CAVEAT)):
        sentence = ask(results(saves, car_later=BASE - saved)).sentence
        rupees = {49_999: "", 50_000: "500", 123_456: "1,200"}[saved]
        line = (
            f" Charging the car at another time saves at least Rs {rupees} a year, battery or not."
        )
        expected = NO if saves == 100 else YES + CAVEAT
        assert sentence == expected + (line if named else ""), start


def test_the_car_is_named_only_if_every_reading_saves_that_much() -> None:
    a, b = results(100, "a", car_later=BASE - 90_000), results(100, "b")
    assert ask(a, b).sentence == NO
    both = ask(a, results(100, "b", car_later=BASE - 60_000))
    assert both.sentence.endswith("saves at least Rs 600 a year, battery or not.")


def test_the_saving_is_counted_from_the_cheapest_option_without_a_battery() -> None:
    """Rs 16,000 less than doing nothing, and only Rs 100 less than charging the car later."""
    one = Results(
        "one",
        {"do nothing": Option(BASE, 0), "charge the car later": Option(BASE - 1_590_000, 0)},
        (Option(BASE - 1_600_000, 0),),
    )
    assert ask(one).verdict == "no"
    # Rs 27,100 and Rs 11,000: the turning prices follow the Rs 11,000.
    far = Results(
        "one",
        {"do nothing": Option(BASE, 0), "charge the car later": Option(BASE - 1_610_000, 0)},
        (Option(BASE - 2_710_000, 0),),
    )
    assert [t.rupees for t in ask(far).turns] == [22_000, None]


def test_doing_nothing_alone_is_not_enough_to_compare_with() -> None:
    for without in ({}, {"do nothing": Option(1, 0)}):
        with pytest.raises(ValueError, match="more than doing nothing"):
            ask(Results("one", without, (Option(1, 0),)))


def test_an_option_without_a_battery_gives_nothing_from_one() -> None:
    without = {"do nothing": Option(1, 0), "charge the car later": Option(1, 0, 5)}
    with pytest.raises(ValueError, match="without a battery"):
        ask(Results("one", without, (Option(1, 0),)))


def test_each_end_of_the_lifetime_has_its_own_shape() -> None:
    found = ask(results(9000))
    assert found.depends_on == ("price", "years")
    assert [(t.years, t.shape, t.rupees) for t in found.turns] == [
        (10, "never", None),
        (15, "below", 27_000),
    ]
    assert found.sentence == (
        "It depends. A 5 kWh battery pays at none of the prices we looked at if it lasts 10 years, "
        "and only below Rs 1,35,000 (Rs 27,000 per kWh of its size) if it lasts 15." + CAVEAT
    )
    assert ask(results(12_000)).sentence == (
        "It depends. A 5 kWh battery pays only below Rs 1,20,000 (Rs 24,000 per kWh of its size) "
        "if it lasts 10 years, and can pay at every price we looked at if it lasts 15." + CAVEAT
    )
    wide = Range((1_000_000, 3_000_000), (10, 15), (100_000, 100_000), (0, 0))
    assert ask(results(9000), span=wide).sentence == (
        "It depends. A 5 kWh battery pays only below Rs 90,000 (Rs 18,000 per kWh of its size) if "
        "it lasts 10 years, and below Rs 1,35,000 (Rs 27,000 per kWh) if it lasts 15." + CAVEAT
    )


@pytest.mark.parametrize(
    ("saves", "shape", "rupees"),
    [(14_999, "below", 30_000), (15_000, "below", 30_000), (15_001, "every", None)],
)
def test_a_turning_price_above_every_offer_is_said_as_every_price(
    saves: int, shape: str, rupees: int | None
) -> None:
    """The highest price is Rs 30,000, and at 10 years it breaks even with Rs 15,000 saved."""
    span = Range((2_000_000, 3_000_000), (10, 10), (100_000, 100_000), (0, 1000))
    turn = ask(results(saves), span=span).turns[0]
    assert (turn.shape, turn.rupees) == (shape, rupees)


@pytest.mark.parametrize(
    ("saves", "printed"), [(9000, 18_000), (9001, 18_100), (8999, 18_000), (8950, 17_900)]
)
def test_a_turning_price_is_rounded_up(saves: int, printed: int) -> None:
    wide = Range((1_000_000, 3_000_000), (10, 10), (100_000, 100_000), (0, 0))
    assert ask(results(saves), span=wide).turns[0].rupees == printed


def test_the_price_of_the_whole_battery_is_that_of_a_kwh_times_its_size() -> None:
    """Rs 9,000 a year for 10 years is Rs 90,000. For 5.12 kWh that is Rs 17,578 for each kWh."""
    wide = Range((1_000_000, 3_000_000), (10, 10), (100_000, 100_000), (0, 0))
    found = ask(results(9000), span=wide, capacity=5120)
    # Both are rounded up to the next hundred: 17,600 x 5.12 = 90,112.
    assert [(t.rupees, t.whole_rupees) for t in found.turns] == [(17_600, 90_200)]
    assert "pays only below Rs 90,200 (Rs 17,600 per kWh of its size) if" in found.sentence
    for turn in (*ask(results(100)).turns, *ask(results(12_000)).turns):
        assert (turn.rupees is None) == (turn.whole_rupees is None)


@pytest.mark.parametrize(
    ("rupees", "said"),
    [
        (600, "600"),
        (1000, "1,000"),
        (99_900, "99,900"),
        (100_000, "1,00,000"),
        (12_345_600, "1,23,45,600"),
    ],
)
def test_amounts_are_grouped_as_in_india(rupees: int, said: str) -> None:
    without = {"do nothing": Option(rupees * 100, 0), "charge the car later": Option(0, 0)}
    found = ask(Results("one", without, (Option(0, 0),)))
    assert f" saves at least Rs {said} a year, battery or not." in found.sentence


def test_a_lifetime_that_no_seller_promises_is_said() -> None:
    long = Range((2_000_000, 3_000_000), (5, 15), (100_000, 100_000), (0, 0))
    found = ask(results(9000), span=replace(long, longest_assumed=True))
    assert "per kWh of its size) if it lasts 15, which no seller promises." in found.sentence
    assert "promises" not in ask(results(9000), span=long).sentence


def test_where_only_the_worst_case_fails_the_sentence_says_what_decides() -> None:
    span = Range((2_000_000, 2_000_000), (10, 10), (3000, 6000), (0, 1000))
    found = ask(results(12_000, discharged_wh=2_500_000), span=span)
    assert found.depends_on == ("cycles", "interest")
    assert found.sentence == (
        "It depends on how many charges it is good for and on the interest rate. A 5 kWh "
        "battery can pay here at every price and lifetime we looked at, but not in every case."
        + CAVEAT
    )


def real(*savings: int) -> Answer:
    half_a_charge = 5120 * 365 // 2
    readings = [results(s, str(n), discharged_wh=half_a_charge) for n, s in enumerate(savings)]
    return ask(*readings, span=REAL, capacity=5120)


def test_what_decides_inside_the_range_is_named_too() -> None:
    """At the ends of the range both readings agree. At Rs 18,000 and 8 years they don't."""
    assert "reading" in real(13_300, 8_200).depends_on
    assert "interest" in real(20_000).depends_on
    found = real(25_000)
    assert found.sentence == (
        "It depends on the interest rate. A 5.12 kWh battery can pay here at every price and "
        "lifetime we looked at, but not in every case." + CAVEAT
    )


def test_readings_that_differ_say_which_one_the_prices_are_for() -> None:
    assert ask(results(16_000, "a"), results(20_000, "b")).verdict == "yes"
    assert ask(results(0, "a"), results(100, "b")).verdict == "no"
    found = ask(results(12_000, "a"), results(0, "b"))
    assert (found.verdict, found.depends_on) == ("depends", ("price", "years", "reading"))
    assert found.sentence == (
        "It depends. A 5 kWh battery pays only below Rs 1,20,000 (Rs 24,000 per kWh of its size) "
        "if it lasts 10 years, and can pay at every price we looked at if it lasts 15. It also "
        "depends on how the solar rules are read. The prices above are for the reading that helps "
        "a battery most. Under the one that helps it least, it pays at none of those prices."
        + CAVEAT
    )
    found = ask(results(16_000, "a"), results(0, "b"))
    assert found.sentence.startswith(
        "It depends on how the solar rules are read. A 5 kWh battery can pay here at every price "
        "and lifetime we looked at, but not in every case. Under the reading that helps a battery "
        "least, it pays at none of those prices."
    )


@pytest.mark.parametrize(
    ("saves", "margin", "verdict"),
    [
        # A "no": the closest point costs 20,000 / 3 = 6,666.67 rupees a year.
        (3333, Fraction(666_667, 333_300), "no"),
        (3334, Fraction(666_667, 333_400), "depends"),
        # A "yes": the closest point costs 15,000 rupees a year.
        (30_000, Fraction(2), "yes"),
        (29_999, Fraction(29_999, 15_000), "depends"),
    ],
)
def test_the_margin_decides_whether_an_answer_stands(
    saves: int, margin: Fraction, verdict: str
) -> None:
    for unknown in ({"missing": (gap("a tax"),)}, {"disputed": True}):
        found = ask(results(saves, **unknown))  # type: ignore[arg-type]
        assert (found.margin, found.verdict) == (margin, verdict)


def test_an_item_with_a_highest_rate_needs_no_margin() -> None:
    """Its effect is worked out in rupees. The page can still list it."""
    both = (gap("a tax"), surcharge("2.00"))
    found = ask(results(4444, missing=both))  # a margin of 1.5
    assert (found.verdict, found.named) == ("depends", ("a tax",))
    assert found.missing == ("a tax", "the fuel surcharge")
    assert ask(results(2000, missing=both)).sentence == NO
    assert ask(results(40_000, missing=both)).sentence == YES + CAVEAT
    for saves, verdict in ((6666, "no"), (15_001, "yes")):
        found = ask(results(saves, missing=(surcharge("2.00"),)))
        assert (found.verdict, found.named) == (verdict, ())
        assert found.missing == ("the fuel surcharge",)


def test_a_close_call_depends_on_what_is_missing() -> None:
    found = ask(results(5000, missing=(gap("a tax"),)))
    assert (found.verdict, found.figures, found.depends_on) == ("depends", "no", ("missing",))
    assert found.sentence == (
        "It depends on what isn't in this bill: a tax. As billed here, a 5 kWh battery doesn't "
        "pay, but it would only have to save more than 1.3 times as much."
    )
    found = ask(results(20_000, missing=(gap("a tax"),)))
    assert found.sentence == (
        "It depends on what isn't in this bill: a tax. As billed here, a 5 kWh battery can pay, "
        "but not if it saved 25% less." + CAVEAT
    )
    found = ask(results(6600, missing=(gap("a tax"),)))
    assert found.sentence.endswith("but it would only have to save a little more.")


def test_the_margin_is_the_closest_of_every_reading_and_run() -> None:
    found = ask(results(1000, "a"), results(4000, "b", (gap("a tax"),)))
    assert found.margin == Fraction(666_667, 400_000)
    assert found.verdict == "depends"


def test_a_disputed_rule_read_one_way_only_is_held_to_the_same_margin() -> None:
    billing = {"scheme": "kerala-2025-net-billing", "disputed": True}
    found = ask(results(100, **billing))  # type: ignore[arg-type]
    assert found.sentence == NO + " The solar rules used here are in dispute."
    found = ask(results(5000, **billing))  # type: ignore[arg-type]
    assert (found.verdict, found.depends_on) == ("depends", ("dispute",))
    assert found.sentence.startswith("It depends on solar rules that are in dispute. As billed")
    # With both sets of rules run, they are two readings and nothing is in dispute.
    old = results(16_000, "old", scheme="kerala-2020-net-metering", disputed=True)
    new = results(16_000, "new", scheme="kerala-2025-net-metering", disputed=True)
    assert ask(old, new).sentence == YES + CAVEAT


def test_a_battery_that_saves_nothing_has_no_margin_to_give() -> None:
    for saves in (0, -500):
        found = ask(results(saves, missing=(gap("a tax"),)))
        assert (found.verdict, found.margin, found.sentence) == ("no", None, NO)


def test_with_nothing_unknown_a_close_answer_stands() -> None:
    found = ask(results(6000))
    assert (found.verdict, found.margin) == ("no", Fraction(666_667, 600_000))


def test_where_the_figures_depend_the_larger_items_are_still_named() -> None:
    both = (gap("a tax"), surcharge("2.00"))
    found = ask(results(11_000, missing=both))
    assert found.depends_on == ("price", "years")
    assert found.margin is None
    assert found.named == ("a tax",)
    assert found.sentence.endswith("if it lasts 15. Also not in this bill: a tax." + CAVEAT)


HINDSIGHT = (
    "This is for the way to run the battery that turned out cheapest, picked once the year was "
    "over. A battery in your home can't do that, so it can save less."
)


def test_hindsight_is_told_wherever_a_battery_can_pay() -> None:
    tax = (gap("a tax"),)
    for can_pay in (results(40_000), results(12_000), results(20_000, missing=tax)):
        for span in (SPAN, SPAN.offer(100_000, "5", 10)):
            assert ask(can_pay, span=span).hindsight == HINDSIGHT
    # A "no" is not weaker for it, and neither is one that is close.
    for cannot in (results(100), results(5000), results(5000, missing=tax)):
        assert ask(cannot).hindsight is None
    # Without the surcharge it can't pay and with it it can.
    assert ask(with_units(6000, 5000)).hindsight == HINDSIGHT


CUTS = (
    " A battery can also carry you through power cuts while its charge lasts. We count what that "
    "energy costs, and put no price on having light."
)


def test_a_year_with_power_cuts_says_how_they_count() -> None:
    for saves, said in ((100, NO), (40_000, YES + CAVEAT)):
        one = replace(results(saves), cuts=True)
        assert ask(one).sentence == said + CUTS
        assert ask(results(saves)).sentence == said
    # It stands before what helps with or without a battery.
    moved = replace(results(100, car_later=BASE - 50_000), cuts=True)
    assert ask(moved).sentence == (
        NO
        + CUTS
        + " Charging the car at another time saves at least Rs 500 a year, battery or not."
    )


def on_contract(*bills: tuple[int, int], car_moved: bool = False) -> list[Results]:
    """One reading for each pair of yearly bills, in rupees, on the own contract and the other."""
    return [
        replace(
            results(100, str(n)),
            contract=Contract(2000, 4000, 3401, before * 100, after * 100, car_moved),
        )
        for n, (before, after) in enumerate(bills)
    ]


def test_a_contract_that_fits_better_is_told_with_both_bills() -> None:
    assert ask(*on_contract((133_120, 131_200))).sentence == (
        NO + " Your contract is for 2 kW and you use up to 3.5. One for 4 kW ends the double "
        "charge and saves Rs 1,920 a year: without a battery you would pay Rs 1,31,200 and not "
        "Rs 1,33,120. We compared the battery on that contract."
    )
    # Two ways to read the solar rules give other bills.
    assert ask(*on_contract((33_120, 31_200), (30_000, 28_100))).sentence == (
        NO + " Your contract is for 2 kW and you use up to 3.5. One for 4 kW ends the double "
        "charge and saves at least Rs 1,900 a year: without a battery you would pay Rs 28,100 to "
        "31,200 and not Rs 30,000 to 33,120. We compared the battery on that contract."
    )
    moved = ask(*on_contract((33_120, 31_200), car_moved=True)).sentence
    assert moved.startswith(
        NO + " Your contract is for 2 kW and you use up to 3.5, even if the car is charged at "
        "another time. One for 4 kW ends"
    )


def test_every_reading_needs_the_same_contract_and_the_same_cuts() -> None:
    (one,) = on_contract((33_120, 31_200))
    for other in (
        results(100, "b"),
        replace(one, reading="b", contract=Contract(2000, 5000, 3401, 2, 1, False)),
        replace(one, reading="b", cuts=True),
    ):
        with pytest.raises(ValueError, match="the same power cuts and the same contract"):
            ask(one, other)


def test_what_a_reading_stands_on_and_leaves_out_is_always_said() -> None:
    note = "Not worked out: another way to sell."
    one = results(100, "a", rules="the old rules", left_out=note)
    two = results(100, "b", rules="the new rules", left_out=note)
    assert ask(one, two).sentence == (
        NO + " This is worked out under the old rules and the new rules. " + note
    )


def test_a_dispute_is_said_once_beside_the_rules_it_is_about() -> None:
    one = results(100, scheme="s", disputed=True, rules="the new rules", left_out="Not that.")
    assert ask(one).sentence == (
        NO + " This is worked out under the new rules, which are in dispute. Not that."
    )


def test_made_up_parts_are_said() -> None:
    found = ask(results(90_000), simulated=SIMULATED)
    assert found.sentence.startswith("With simulated household use and car sessions: yes. ")


def test_a_visitors_offer_is_rupees_for_a_size() -> None:
    offer = SPAN.offer(125_000, "5", 8)
    assert offer == Range(
        (2_500_000, 2_500_000), (8, 8), SPAN.cycles, SPAN.interest, own=True, capacity_wh=5000
    )
    assert SPAN.offer(31_999, "2.56", 5).price == (1_249_961, 1_249_961)
    assert SPAN.offer(125_000, "5", 8, cycles=4000).cycles == (4000, 4000)
    with pytest.raises(ValueError, match="another size"):
        ask(results(1), span=offer, capacity=5120)


@pytest.mark.parametrize(("rupees", "kwh", "years"), [(10_000, "5", 1), (1_000_000, "5", 25)])
def test_the_edges_of_what_a_battery_costs_are_taken(rupees: int, kwh: str, years: int) -> None:
    assert SPAN.offer(rupees, kwh, years).years == (years, years)


@pytest.mark.parametrize(
    ("rupees", "kwh", "years", "why"),
    [
        (9_999, "5", 5, "Rs 2,000 to Rs 2,00,000"),
        (1_000_001, "5", 5, "Rs 2,000 to Rs 2,00,000"),
        (1_600_000, "5", 5, "Rs 2,000 to Rs 2,00,000"),
        (1000.5, "5", 5, "whole rupees"),
        (100_000, "0", 5, "kWh"),
        (100_000, "5", 26, "1 to 25 years"),
        (100_000, "5", 0, "1 to 25 years"),
        (100_000, "5", 100, "1 to 25 years"),
    ],
)
def test_an_offer_that_no_battery_could_be_is_refused(
    rupees: Any, kwh: str, years: int, why: str
) -> None:
    with pytest.raises(ValueError, match=why):
        SPAN.offer(rupees, kwh, years)


OFFER = SPAN.offer(125_000, "5", 5)
WARRANTY = "Over the 5 years of its warranty, this 5 kWh offer"


def test_a_visitors_offer_is_spoken_of_as_that_offer() -> None:
    assert ask(results(30_000), span=OFFER).sentence == (
        f"Yes. {WARRANTY} can pay for itself here." + TAKEN
    )
    assert ask(results(100), span=OFFER).sentence == (
        f"No. {WARRANTY} doesn't pay for itself here. It would not pay even if it lasted 25 years."
    )


def test_an_offer_that_does_not_pay_says_how_long_it_would_have_to_last() -> None:
    """Rs 1,25,000 over 7 years is more than Rs 16,000 a year, and over 8 it is less."""
    plain = ask(results(16_000), span=SPAN.offer(125_000, "5", 7))
    assert plain.sentence.endswith("It would have to last 8 years.")
    assert ask(results(16_000), span=SPAN.offer(125_000, "5", 8)).verdict == "yes"
    loan = replace(SPAN, interest=(0, 865)).offer(125_000, "5", 5)
    assert ask(results(16_000), span=loan).sentence.endswith(
        "here. It would have to last 8 years without interest, or 14 with a loan at 8.65%."
    )
    # The interest alone is Rs 10,812 a year.
    assert ask(results(9000), span=loan).sentence.endswith(
        "It would have to last 14 years without interest; with a loan at 8.65% it would not pay "
        "even in 25."
    )
    half = 5120 * 365 // 2
    one = results(9000, discharged_wh=half)
    real_offer = REAL.offer(67_000, "5.12", 5)
    assert ask(one, span=real_offer, capacity=5120).sentence.endswith(
        "It would have to last 8 years without interest, or 13 with a loan at 8.65%."
    )
    # A close call says it too.
    close = ask(results(20_000, missing=(gap("a tax"),)), span=OFFER)
    assert close.sentence == (
        "It depends on what isn't in this bill: a tax. As billed here, this 5 kWh offer doesn't "
        "pay over the 5 years of its warranty, but the battery would only have to save more than "
        "1.2 times as much. It would have to last 7 years."
    )


def test_an_offer_that_depends_says_on_what() -> None:
    span = Range((2_000_000, 3_000_000), (10, 15), (3000, 6000), (0, 1000))
    used = span.offer(120_000, "5", 10)
    found = ask(results(14_000, discharged_wh=2_500_000), span=used)
    assert found.turns == ()
    assert found.sentence == (
        "Whether this 5 kWh offer pays over the 10 years of its warranty depends on how many "
        "charges it is good for and on the interest rate." + TAKEN
    )


@pytest.mark.parametrize(
    "bad",
    [
        {"price": (-1, 1)},
        {"price": (2, 1)},
        {"years": (0, 1)},
        {"cycles": (0, 1)},
        {"interest": (-1, 0)},
        {"interest": (2, 1)},
    ],
)
def test_bad_ranges_are_refused(bad: dict[str, Any]) -> None:
    given: dict[str, Any] = {"price": (1, 2), "years": (1, 2), "cycles": (1, 2), "interest": (0, 1)}
    with pytest.raises(ValueError, match="range"):
        Range(**(given | bad))


def test_every_reading_needs_the_same_options() -> None:
    a = results(1, "a")
    b = Results("b", {"do nothing": Option(1, 0), "another": Option(1, 0)}, a.battery)
    with pytest.raises(ValueError, match="the same options"):
        ask(a, b)
    with pytest.raises(ValueError, match="no results"):
        ask()
    with pytest.raises(ValueError, match="with a battery"):
        ask(Results("a", a.without, ()))
    with pytest.raises(ValueError, match="the same highest rate"):
        ask(a, results(1, "b", (surcharge("2.00"),)))


VALUES = (
    range(500_000, 4_000_000, 50_000),
    range(5, 21),
    range(2000, 10_001, 500),
    range(0, 1501, 100),
)


@pytest.mark.parametrize("seed", [1, 2, 3, 4])
def test_no_point_inside_the_range_contradicts_the_answer(seed: int) -> None:
    """The surcharge is one more thing that can lie anywhere from its least to its most."""
    rng = random.Random(seed)
    for index in range(300):
        span = Range(
            *(tuple(sorted(rng.choices(values, k=2))) for values in VALUES)  # type: ignore[arg-type]
        )
        first = rng.randrange(-100_000, 2_000_000)
        item = surcharge(f"{rng.randrange(1, 300) / 100:.2f}", rng.choice((None, "0", "0.25")))
        most = item.highest.with_duty if item.highest and index % 2 else 0
        units = rng.choice((0, 200_000, 3_000_000))
        readings = [
            Results(
                str(n),
                {
                    "do nothing": Option(BASE, 5_000_000),
                    "charge the car later": Option(
                        BASE + rng.randrange(-300_000, 300_001),
                        5_000_000 + rng.randrange(-units, units + 1) // 3,
                    ),
                },
                tuple(
                    Option(
                        BASE - int(first * rng.uniform(0.6, 1)),
                        5_000_000 + rng.randrange(-units, units + 1),
                        rng.randrange(4_000_000),
                    )
                    for _ in range(2)
                ),
                (item,) if most else (),
            )
            for n in range(rng.randrange(1, 3))
        ]
        found = ask(*readings, span=span)

        def pays(one: Results, point: list[int], rate: int) -> bool:
            def cost(option: Option) -> int:
                return option.cost + rounded(option.billed_wh * rate, 100_000)

            without = min(map(cost, one.without.values()))
            return any(
                without - cost(run) > yearly_cost(point[0], CAPACITY, *point[1:], run.discharged_wh)
                for run in one.battery
            )

        axes = span.axes()
        kindest = [axes[0][0], axes[1][1], axes[2][1], axes[3][0]]
        hardest = [axes[0][1], axes[1][0], axes[2][0], axes[3][1]]
        verdicts = [
            "yes"
            if all(pays(one, hardest, rate) for one in readings)
            else "depends"
            if any(pays(one, kindest, rate) for one in readings)
            else "no"
            for rate in (0, most)
        ]
        by_surcharge = "surcharge" in found.depends_on
        if verdicts[0] != verdicts[1]:
            assert by_surcharge
        elif verdicts[0] == "depends":
            assert by_surcharge == (found.turns != (found.turns_at_highest or found.turns))
        elif found.figures == "depends":
            assert found.depends_on == ("surcharge",)
        seen: set[bool] = set()
        for _ in range(60):
            point = [rng.choice((low, high, rng.randint(low, high))) for low, high in axes]
            seen.update(pays(one, point, rng.randint(0, most)) for one in readings)
            # What decides is told for the bill as it is, or for both ends if both are named.
            rate = rng.choice((0, most)) if by_surcharge else 0
            here = [pays(one, point, rate) for one in readings]
            seen.update(here)
            if len(set(here)) > 1:
                assert "reading" in found.depends_on
            if found.figures != "depends":
                continue
            for axis, name in enumerate(("price", "years", "cycles", "interest")):
                for other in (*axes[axis], rng.randint(*axes[axis])):
                    moved = [*point]
                    moved[axis] = other
                    if pays(readings[0], moved, rate) != here[0]:
                        assert name in found.depends_on, (name, point, other)
        # The ends decide the figures, so a point inside may only agree with them.
        assert found.figures == "depends" or seen == {found.figures == "yes"}
        for rate, turns in ((0, found.turns), (most, found.turns_at_highest)):
            for turn in turns:
                kind = [turn.years, span.cycles[1], span.interest[0]]
                low, high = span.price
                at = {
                    price: any(pays(one, [price, *kind], rate) for one in readings)
                    for price in (low, high, *((turn.rupees * 100,) if turn.rupees else ()))
                }
                # No reading, however kind the rest, pays at the price that is given, and one of
                # them pays if a kWh costs Rs 100 less.
                if turn.rupees:
                    under = max(turn.rupees * 100 - 10_000, low)
                    assert not at[turn.rupees * 100]
                    assert any(pays(one, [under, *kind], rate) for one in readings)
                assert (at[low], at[high]) == {
                    "never": (False, False),
                    "below": (True, False),
                    "every": (True, True),
                }[turn.shape]
        assert "kWh battery" in found.sentence
        assert not re.search(r"\bbest\b", found.sentence)


def with_units(
    rupees_saved: int, units_saved: int, reading: str = "one", item: Missing | None = None
) -> Results:
    """A battery that saves so much without the surcharge, and has so many units less billed."""
    without = {name: Option(BASE, 5_000_000) for name in ("do nothing", "charge the car later")}
    run = Option(BASE - rupees_saved * 100, 5_000_000 - units_saved * 1000)
    return Results(reading, without, (run,), (item or surcharge("2.00"),))


NAMED = "It depends on the fuel surcharge, which changes from month to month. "
AT_MOST = "at Rs 2.00 a unit, the highest that we found in an official text, "
WITHOUT = NAMED + "Without it, a 5 kWh battery "
NEVER = (
    "doesn't pay for itself here, even at the lowest price and longest life we looked at. "
    + AT_MOST.capitalize().replace("rs", "Rs")
    + "it "
)
ALWAYS = "can pay for itself here, at every price and lifetime we looked at."


@pytest.mark.parametrize(
    ("rupees", "units", "sentence", "depends_on"),
    [
        # Rs 6,000 is less than the least cost, Rs 6,666.67. With 1,000 units at Rs 2 it is 8,000.
        (
            6000,
            1000,
            WITHOUT + NEVER + "pays at none of the prices we looked at if it lasts 10 years, and "
            "only below Rs 1,20,000 (Rs 24,000 per kWh of its size) if it lasts 15.",
            ("surcharge", "price", "years"),
        ),
        # Rs 16,000 is over the highest cost, Rs 15,000.
        (6000, 5000, WITHOUT + NEVER + ALWAYS, ("surcharge",)),
        # A battery that buys more units pays less with a surcharge.
        (
            16_000,
            -1000,
            WITHOUT + ALWAYS + " At Rs 2.00 a unit, the highest that we found in an official text, "
            "it pays only below Rs 1,40,000 (Rs 28,000 per kWh of its size) if it lasts 10 years, "
            "and can pay at every price we looked at if it lasts 15.",
            ("surcharge", "price", "years"),
        ),
    ],
)
def test_the_surcharge_is_named_if_its_two_ends_disagree(
    rupees: int, units: int, sentence: str, depends_on: tuple[str, ...]
) -> None:
    found = ask(with_units(rupees, units))
    assert (found.verdict, found.figures, found.margin) == ("depends", "depends", None)
    assert found.depends_on == depends_on
    assert found.sentence == sentence + CAVEAT
    assert found.missing == ("the fuel surcharge",)


@pytest.mark.parametrize(
    ("rupees", "units", "margin"),
    [
        (5000, 800, Fraction(666_667, 660_000)),
        (6600, -1000, Fraction(666_667, 660_000)),
        (17_000, -900, Fraction(1_520_000, 1_500_000)),
        (15_200, 1000, Fraction(1_520_000, 1_500_000)),
    ],
)
def test_an_answer_that_holds_at_both_ends_does_not_name_the_surcharge(
    rupees: int, units: int, margin: Fraction
) -> None:
    """A "no" is measured at the end that is better for the battery, a "yes" at the worse one."""
    found = ask(with_units(rupees, units))
    assert found.sentence == (NO if rupees < 10_000 else YES + CAVEAT)
    assert (found.margin, found.depends_on, found.named) == (margin, (), ())


def with_a_tax(rupees: int, units: int, reading: str = "one", **more: Any) -> Results:
    """As above, and the bill leaves out a tax as well."""
    one = with_units(rupees, units, reading)
    return replace(one, missing=(gap("a tax"), *one.missing), **more)


def test_how_close_an_answer_is_is_told_for_the_bill_as_it_is() -> None:
    """Rs 17,000 less 12% is under Rs 15,000. With the surcharge it saves only Rs 15,200."""
    found = ask(with_a_tax(17_000, -900))
    assert found.margin == Fraction(1_520_000, 1_500_000)
    assert (found.depends_on, found.named) == (("missing",), ("a tax",))
    assert found.sentence.startswith(
        "It depends on what isn't in this bill: a tax. As billed here, a 5 kWh battery can pay, "
        "but not if it saved 12% less."
    )
    # Rs 5,000 is a third short of Rs 6,666.67. With the surcharge it is Rs 6,600.
    found = ask(with_a_tax(5000, 800))
    assert found.margin == Fraction(666_667, 660_000)
    assert (found.depends_on, found.named) == (("missing",), ("a tax",))
    assert found.sentence == (
        "It depends on what isn't in this bill: a tax. As billed here, a 5 kWh battery doesn't "
        "pay, but it would only have to save more than 1.3 times as much."
    )


HIGHEST = "At a fuel surcharge of Rs 2.00 a unit, the highest that we found in an official text, it"


@pytest.mark.parametrize(
    ("rupees", "units", "sentence"),
    [
        # Rs 2,000 needs 3.3 times as much, which stands on its own. Rs 5,000 needs 1.3 times.
        (
            2000,
            1500,
            "As billed here, a 5 kWh battery doesn't pay, and it would have to save more than 3.3 "
            f"times as much. {HIGHEST} doesn't pay, but it would only have to save more than 1.3 "
            "times as much.",
        ),
        (
            0,
            3300,
            f"As billed here, a 5 kWh battery saves nothing. {HIGHEST} doesn't pay, but it would "
            "only have to save a little more.",
        ),
        # Rs 40,000 pays with 62% less. Rs 20,000 doesn't pay with 25% less.
        (
            40_000,
            -10_000,
            "As billed here, a 5 kWh battery can pay, but not if it saved 63% less. "
            f"{HIGHEST} can pay, but not if it saved 25% less." + CAVEAT,
        ),
    ],
)
def test_a_surcharge_that_alone_brings_an_answer_close_is_named(
    rupees: int, units: int, sentence: str
) -> None:
    found = ask(with_a_tax(rupees, units))
    assert found.margin is not None
    assert found.margin < 2
    assert (found.depends_on, found.named) == (
        ("surcharge", "missing"),
        ("a tax", "the fuel surcharge"),
    )
    start = "It depends on what isn't in this bill: a tax and the fuel surcharge. "
    assert found.sentence == start + sentence
    # Beside rules in dispute the surcharge is named in the same way.
    found = ask(replace(with_units(rupees, units), disputed=True))
    assert found.depends_on == ("surcharge", "dispute", "missing")
    start = (
        "It depends on solar rules that are in dispute and on what isn't in this bill: the fuel "
        "surcharge. "
    )
    assert found.sentence == start + sentence


def test_where_the_prices_at_the_two_ends_differ_both_are_said() -> None:
    cheap = "only below Rs 1,20,000 (Rs 24,000 per kWh of its size) if it lasts 10 years"
    dear = "only below Rs 1,30,000 (Rs 26,000 per kWh of its size) if it lasts 10 years"
    rest = ", and can pay at every price we looked at if it lasts 15."
    for rupees, units, first, last in ((12_000, 500, cheap, dear), (13_000, -500, dear, cheap)):
        found = ask(with_units(rupees, units))
        assert found.depends_on == ("surcharge", "price", "years")
        assert found.sentence == (
            f"{WITHOUT}pays {first}{rest} At Rs 2.00 a unit, the highest that we found in an "
            f"official text, it pays {last}{rest}" + CAVEAT
        )
        assert [t.rupees for t in found.turns] == [24_000 if first == cheap else 26_000, None]
        assert [t.rupees for t in found.turns_at_highest] == [
            24_000 if last == cheap else 26_000,
            None,
        ]


def test_prices_that_print_alike_at_both_ends_are_said_once() -> None:
    """Rs 11,990 and Rs 11,994 a year: Rs 23,980 and Rs 23,988 for each kWh."""
    found = ask(with_units(11_990, 2))
    assert found.depends_on == ("price", "years")
    assert found.turns_at_highest == ()
    assert found.sentence == ask(results(12_000)).sentence


def test_every_price_is_said_only_if_it_holds_at_both_ends() -> None:
    """Rs 21,000 a year pays for Rs 21,000 a kWh over 5 years, and the highest price is 22,070.
    With 3,000 units at Rs 2 it is Rs 27,000, which pays without interest and not with 8.65%.
    """
    found = ask(with_units(21_000, 3000), span=REAL)
    every = "can pay here at every price and lifetime we looked at, but not in every case."
    assert found.sentence == (
        f"{WITHOUT}pays only below Rs 1,05,000 (Rs 21,000 per kWh of its size) if it lasts 5 "
        "years, and can pay at every price we looked at if it lasts 15. At Rs 2.00 a unit, the "
        f"highest that we found in an official text, it {every} It also depends on the interest "
        "rate." + CAVEAT
    )
    found = ask(with_units(24_000, 1500), span=REAL)
    assert found.sentence == f"It depends on the interest rate. A 5 kWh battery {every}" + CAVEAT


def test_what_decides_is_told_for_the_bill_as_it_is() -> None:
    """The rated charges matter only to a battery that is used. The surcharge lifts that run from
    Rs 9,995 to 11,995 a year, just above the Rs 11,990 of an idle one. No price prints differently.
    """
    span = Range((2_000_000, 3_000_000), (10, 15), (3000, 100_000), (0, 0))
    without = {name: Option(BASE, 5_000_000) for name in ("do nothing", "charge the car later")}
    idle = Option(BASE - 1_199_000, 5_000_000)
    used = Option(BASE - 999_500, 4_000_000, 2_500_000)
    one = Results("one", without, (idle, used), (surcharge("2.00"),))
    assert ask(one, span=span).depends_on == ("price", "years")
    lifted = replace(used, cost=used.cost - 200_000)
    billed = Results("one", without, (idle, lifted))
    assert ask(billed, span=span).depends_on == ("price", "years", "cycles")


def test_an_option_that_gets_cheaper_in_between_is_seen() -> None:
    """Beside one option the battery saves Rs 6,000 and then 8,000, beside the other the reverse.

    So at both ends it saves Rs 6,000, too little, and at Rs 1.00 a unit 7,000, which is enough.
    """
    run = Option(BASE, 5_000_000)
    without = {
        "do nothing": Option(BASE + 600_000, 6_000_000),
        "charge the car later": Option(BASE + 800_000, 4_000_000),
    }
    found = ask(Results("one", without, (run,), (surcharge("2.00"),)))
    assert found.depends_on == ("surcharge",)
    for turns in (found.turns, found.turns_at_highest):
        assert [turn.shape for turn in turns] == ["never", "never"]
    assert found.sentence == (
        NAMED + "Without it and " + AT_MOST + "a 5 kWh battery doesn't pay for itself here, even "
        "at the lowest price and longest life we looked at. In between it may." + CAVEAT
    )


def test_a_yes_that_needs_another_run_at_each_end_may_fail_in_between() -> None:
    """Each run saves Rs 16,000 at its own end and 12,000 at the other: at Rs 1.00 only 14,000."""
    without = {name: Option(BASE, 5_000_000) for name in ("do nothing", "charge the car later")}
    runs = (Option(BASE - 1_600_000, 7_000_000), Option(BASE - 1_200_000, 3_000_000))
    found = ask(Results("one", without, runs, (surcharge("2.00"),)))
    assert found.depends_on == ("surcharge",)
    assert found.sentence == (
        NAMED + "Without it and " + AT_MOST + "a 5 kWh battery " + ALWAYS + " In between it may "
        "not." + CAVEAT
    )


@pytest.mark.parametrize(
    ("duty", "verdict"), [("0", "no"), (None, "no"), ("0.5", "depends"), ("0.2", "no")]
)
def test_the_duty_on_the_surcharge_counts_and_the_printed_rate_is_said(
    duty: str | None, verdict: str
) -> None:
    """300 units at Rs 2.00 add Rs 600 to Rs 6,000. With 50 paise of duty they add Rs 750."""
    found = ask(with_units(6000, 300, item=surcharge("2.00", duty)))
    assert found.verdict == verdict
    assert ("at rs 2.00 a unit" in found.sentence.lower()) == (verdict == "depends")


def test_the_surcharge_and_the_reading_can_both_decide() -> None:
    # Without the surcharge only the first reading pays, and with it both do at every price.
    found = ask(with_units(12_000, 2000, "a"), with_units(2000, 7000, "b"))
    assert found.depends_on == ("surcharge", "price", "years", "reading")
    assert found.sentence == (
        WITHOUT + "pays only below Rs 1,20,000 (Rs 24,000 per kWh of its size) if it lasts 10 "
        "years, and can pay at every price we looked at if it lasts 15. At Rs 2.00 a unit, the "
        "highest that we found in an official text, it "
        + ALWAYS
        + " It also depends on how the solar rules are read. "
        "The prices above are for the reading that helps a battery most." + CAVEAT
    )
    found = ask(with_units(16_000, 0, "a"), with_units(6000, 5000, "b"))
    assert found.sentence == (
        WITHOUT + "can pay here at every price and lifetime we looked at, but not in every case. "
        "At Rs 2.00 a unit, the highest that we found in an official text, it " + ALWAYS + " It "
        "also depends on how the solar rules are read." + CAVEAT
    )


def test_a_visitors_offer_can_depend_on_the_surcharge() -> None:
    """Rs 12,500 a year."""
    offer = SPAN.offer(125_000, "5", 10)
    found = ask(with_units(12_000, 500), span=offer)
    assert found.sentence == (
        NAMED + "Without it, this 5 kWh offer doesn't pay for itself here over the 10 years of its "
        "warranty. At Rs 2.00 a unit, the highest that we found in an official text, it can pay "
        "for itself here over the 10 years of its warranty." + TAKEN
    )
    # Where it pays at neither end, how long it would have to last is told for the bill as it is:
    # Rs 1,25,000 at Rs 8,000 a year. With the surcharge it would be 13 years.
    assert ask(with_units(8000, 1000), span=offer).sentence.endswith(
        "doesn't pay for itself here. It would have to last 16 years."
    )
    # A close call says it before it speaks of the surcharge.
    assert ask(with_a_tax(4000, 1500), span=offer).sentence == (
        "It depends on what isn't in this bill: a tax and the fuel surcharge. As billed here, this "
        "5 kWh offer doesn't pay over the 10 years of its warranty, and the battery would have to "
        "save more than 3.1 times as much. It would not pay even if it lasted 25 years. "
        f"{HIGHEST} doesn't pay over the 10 years of its warranty, but the battery would only have "
        "to save more than 1.7 times as much."
    )


@pytest.mark.parametrize(
    ("saves", "units", "named"), [(600, 0, 600), (600, -200, None), (400, 200, None), (700, 9, 700)]
)
def test_what_moving_the_car_saves_holds_at_both_ends(
    saves: int, units: int, named: int | None
) -> None:
    without = {
        "do nothing": Option(BASE, 5_000_000),
        "charge the car later": Option(BASE - saves * 100, 5_000_000 - units * 1000),
    }
    one = Results("one", without, (Option(BASE, 5_000_000),), (surcharge("2.00"),))
    assert (f"at least Rs {named} a year" in ask(one).sentence) == bool(named)
    assert ("Charging the car" in ask(one).sentence) == bool(named)


def test_a_battery_that_costs_nothing_is_never_a_no() -> None:
    """It may always stay idle. Then it costs what no battery costs."""
    rng = random.Random(3)
    unknown: list[dict[str, Any]] = [{}, {"missing": (gap("a tax"),)}, {"disputed": True}]
    free = replace(SPAN, price=(0, 0))
    for saves in (-500, 0, 1, 100, 40_000):
        for more in unknown:
            assert ask(results(saves, **more), span=free).verdict == "yes"
            found = ask(results(saves, **more), span=replace(SPAN, price=(0, 3_000_000)))
            assert found.verdict != "no"
            assert "never" not in [turn.shape for turn in found.turns]
    for _ in range(200):
        one = with_units(rng.randrange(-9000, 9000), rng.randrange(-3000, 3000))
        assert ask(one, span=free).verdict != "no"


def test_more_surcharge_never_makes_a_battery_better_that_buys_more_units() -> None:
    """As in every home without solar, where a battery loses some of what it takes."""
    rng = random.Random(4)
    order = ("no", "depends", "yes")
    for _ in range(300):
        rupees, lost = rng.randrange(20_000), rng.randrange(3000)
        found = [
            ask(with_units(rupees, -lost, item=surcharge(rate)))
            for rate in ("0.01", "0.50", "1.18", "2.35", "4.00")
        ]
        ranks = [order.index(one.verdict) for one in found]
        assert ranks == sorted(ranks, reverse=True) or ranks[0] == 1 == ranks[-1]
        # A "no" stays one, and the prices are those without it.
        assert ranks[0] or not any(ranks)
        assert len({one.turns for one in found if one.turns}) <= 1 or ranks[0] != 1


HALF = 5120 * 365 // 2
ONE_A_DAY = 5120 * 365
OWN = REAL.offer(66_672, "5.12", 5)
USED_UP = (
    "Its 6,000 charges, the most that sellers claim, would be used up before it paid for itself."
)


def own(saves: int, given: int, span: Range = OWN) -> Answer:
    return ask(results(saves, discharged_wh=given), span=span, capacity=5120)


def test_an_offer_whose_charges_run_out_says_so_and_not_that_years_do() -> None:
    """One full charge a day ends 6,000 charges after 16 years, and Rs 4,000 a year needs 17."""
    assert own(4000, ONE_A_DAY).sentence.endswith("doesn't pay for itself here. " + USED_UP)
    # Rs 7,401 pays without interest after 10 years, and with the loan only after 19.
    assert own(7401, ONE_A_DAY).sentence.endswith(
        " without interest; with a loan at 8.65% its 6,000 charges, the most that sellers claim, "
        "would be used up first."
    )
    # Too little however many charges it had.
    assert own(1000, ONE_A_DAY).sentence.endswith("It would not pay even if it lasted 25 years.")


def test_the_most_charges_are_counted_for_how_long_it_would_have_to_last() -> None:
    """Rs 7,000 a year pays after 10 years, which 2,400 charges would not reach."""
    assert "It would have to last 10 years without interest" in own(7000, ONE_A_DAY).sentence


def test_charges_that_a_visitor_gives_are_named_as_its_own() -> None:
    said = own(4000, ONE_A_DAY, REAL.offer(66_672, "5.12", 5, cycles=4000)).sentence
    assert said.endswith("Its 4,000 charges would be used up before it paid for itself.")


@pytest.mark.parametrize("savings", [(14_000, 13_000, 2000), (14_000, 2000, 1900)])
def test_more_than_two_readings_are_not_called_the_other(savings: tuple[int, ...]) -> None:
    readings = [results(s, str(n), discharged_wh=HALF) for n, s in enumerate(savings)]
    said = ask(*readings, span=REAL, capacity=5120).sentence
    assert "for the reading that helps a battery most. Under the one that helps it least, " in said
    assert "the other" not in said


def test_an_own_offer_names_a_reading_that_decides_between_two_rates() -> None:
    """Only between 4.8% and 5.8% interest does one reading pay and the other not."""
    span = REAL.offer(75_000, "5.12", 8)
    readings = [results(s, str(s), discharged_wh=HALF) for s in (12_000, 11_500)]
    found = ask(*readings, span=span, capacity=5120)
    assert found.depends_on == ("interest", "reading")


def test_a_run_that_costs_more_and_gives_more_changes_nothing() -> None:
    good = Option(BASE - 1_200_000, 0, 1_000_000)
    worse = tuple(Option(good.cost + n, 0, good.discharged_wh + n) for n in range(1, 40))
    without = {"do nothing": Option(BASE, 0), "charge the car later": Option(BASE, 0)}
    alone = ask(Results("a", without, (good,)), span=REAL)
    assert ask(Results("a", without, (*worse, good, good)), span=REAL) == alone


def test_many_readings_and_runs_are_answered_quickly() -> None:
    rng = random.Random(1)
    readings = [
        Results(
            str(n),
            {name: Option(9_000_000, 5_000_000) for name in ("do nothing", "charge later")},
            tuple(
                Option(
                    9_000_000 - rng.randrange(400_000, 1_500_000),
                    5_000_000 + rng.randrange(-500_000, 500_000),
                    int(ONE_A_DAY * rng.uniform(0.3, 1.5)),
                )
                for _ in range(40)
            ),
            (surcharge("2.35", "0.376"),),
        )
        for n in range(6)
    ]
    start = time.process_time()
    ask(*readings, span=REAL, capacity=5120)
    # Under a second on one core. The limit here leaves room for a slow or busy machine.
    assert time.process_time() - start < 4


@pytest.mark.parametrize("kwh", ["5,12", "five", "", "5.123456"])
def test_a_size_that_is_no_number_is_refused_as_a_size(kwh: str) -> None:
    with pytest.raises(ValueError, match="size of an offer"):
        SPAN.offer(100_000, kwh, 5)


@pytest.mark.parametrize("years", [5.5, "5"])
def test_a_life_that_is_not_whole_years_is_refused(years: Any) -> None:
    with pytest.raises(ValueError, match="whole years"):
        SPAN.offer(100_000, "5", years)


def test_a_yes_for_an_own_offer_keeps_its_words_about_the_interest() -> None:
    span = replace(SPAN, interest=(0, 865)).offer(125_000, "5", 8)
    assert ask(results(30_000), span=span).sentence == (
        "Yes. Over the 8 years of its warranty, this 5 kWh offer can pay for itself here, also "
        "with a loan at up to 8.65%." + TAKEN
    )
