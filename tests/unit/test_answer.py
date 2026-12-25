"""The one sentence about a battery. Every amount and offer here is invented to reach a case."""

import itertools
import random
import re
from dataclasses import replace
from fractions import Fraction
from typing import Any

import pytest

from batteryornot.answer import Answer, BatteryRun, Range, Results, answer, yearly_cost
from batteryornot.home import SIMULATED
from batteryornot.tariff import Missing

CAPACITY = 5000
# Rs 20,000 to 30,000 a kWh, 10 to 15 years, far more cycles than are used, no interest.
# For 5 kWh that is from 100,000 / 15 = 6,666.67 to 150,000 / 10 = 15,000 rupees a year.
SPAN = Range((2_000_000, 3_000_000), (10, 15), (100_000, 100_000), (0, 0))
BASE = 3_000_000  # paise a year without a battery


def gap(plain: str) -> Missing:
    return Missing(
        item=plain.title(),
        plain=plain,
        about="other",
        why="not found",
        could_change_answer=True,
        searched_on="2026-12-23",  # type: ignore[arg-type]
    )


def results(
    rupees_saved: int,
    reading: str = "one",
    missing: tuple[Missing, ...] = (),
    *,
    discharged_wh: int = 0,
    car_later: int = BASE,
    scheme: str | None = None,
    disputed: bool = False,
) -> Results:
    without = {"do nothing": BASE, "charge the car later": car_later}
    run = BatteryRun(min(without.values()) - rupees_saved * 100, discharged_wh)
    return Results(reading, without, (run,), missing, scheme, disputed)


def ask(*readings: Results, span: Range = SPAN, **more: Any) -> Answer:
    return answer(readings, span, CAPACITY, **more)


def test_a_battery_costs_its_price_spread_over_its_years() -> None:
    assert yearly_cost(2_000_000, CAPACITY, years=10, cycles=6000, rate=0) == 1_000_000


def test_it_lasts_until_its_years_or_its_cycles_are_used_up() -> None:
    def cost(discharged_wh: int) -> Fraction:
        return yearly_cost(2_000_000, CAPACITY, 10, 3000, 0, discharged_wh)

    # 300 full cycles a year use up 3,000 in exactly the 10 years. 600 use them up in 5.
    assert cost(1_500_000) == cost(0) == 1_000_000
    assert cost(3_000_000) == 2_000_000
    assert cost(1_505_000) == Fraction(1_000_000) * Fraction(301, 300)


def test_interest_is_an_annuity() -> None:
    # Rs 100,000 over 10 years at 10%: 100,000 x 0.1 / (1 - 1.1**-10) = 16,274.54 a year.
    assert round(yearly_cost(2_000_000, CAPACITY, 10, 6000, 1000)) == 1_627_454
    assert abs(yearly_cost(2_000_000, CAPACITY, 10, 6000, 1) - 1_000_000) < 600


def test_yes_at_every_price_and_life() -> None:
    found = ask(results(15_001))
    assert (found.verdict, found.figures, found.depends_on, found.turns) == ("yes", "yes", (), ())
    assert found.sentence == (
        "Yes. A home battery can pay for itself here, at every price and lifetime we looked at."
        + CAVEAT
    )


def test_a_tie_does_not_pay_and_an_idle_battery_still_costs() -> None:
    assert ask(results(15_000)).verdict == "depends"
    assert ask(results(0, discharged_wh=0)).verdict == "no"
    # The cheapest yearly cost is 20,000 x 5 / 15 = 6,666.666... rupees.
    assert ask(results(6666)).verdict == "no"
    assert ask(results(6667)).verdict == "depends"


def test_no() -> None:
    found = ask(results(100))
    assert (found.verdict, found.turns) == ("no", ())
    assert found.sentence == (
        "No. A home battery doesn't pay for itself here, even at the lowest price and longest "
        "life we looked at."
    )


def test_the_run_that_is_best_for_the_battery_counts_at_each_point() -> None:
    """One run saves more but wears the battery out sooner."""
    hard = BatteryRun(BASE - 2_000_000, 4_500_000)  # Rs 20,000, 900 cycles a year
    soft = BatteryRun(BASE - 1_550_000, 500_000)  # Rs 15,500, 100 cycles a year
    without = {"do nothing": BASE, "charge the car later": BASE}
    span = Range((3_000_000, 3_000_000), (10, 10), (3000, 9000), (0, 0))
    # With 3,000 cycles the hard run lasts 3.3 years and costs 45,000: only the soft one pays.
    for runs, expected in (((hard,), "depends"), ((hard, soft), "yes")):
        assert ask(Results("one", without, runs), span=span).verdict == expected


def test_moving_the_car_is_part_of_what_a_battery_must_beat() -> None:
    found = ask(results(100, car_later=BASE - 500))
    assert found.verdict == "no"
    assert found.sentence.endswith(
        "life we looked at. Changing when the car charges does lower the bill."
    )


def test_the_saving_is_counted_from_the_cheapest_option_without_a_battery() -> None:
    """Rs 16,000 less than doing nothing, and only Rs 100 less than charging the car later."""
    one = Results(
        "one",
        {"do nothing": BASE, "charge the car later": BASE - 1_590_000},
        (BatteryRun(BASE - 1_600_000, 0),),
    )
    assert ask(one).verdict == "no"
    # Rs 27,100 and Rs 11,000: the turning prices follow the Rs 11,000.
    far = Results(
        "one",
        {"do nothing": BASE, "charge the car later": BASE - 1_610_000},
        (BatteryRun(BASE - 2_710_000, 0),),
    )
    assert [t.rupees for t in ask(far).turns] == [22_000, None]


def test_doing_nothing_alone_is_not_enough_to_compare_with() -> None:
    for without in ({}, {"do nothing": 1}):
        with pytest.raises(ValueError, match="more than doing nothing"):
            ask(Results("one", without, (BatteryRun(1, 0),)))


def test_turning_points_are_given_at_both_ends_of_the_lifetime() -> None:
    # Rs 11,000 saved. It pays below 11,000 x 10 / 5 = 22,000 a kWh at 10 years, 33,000 at 15.
    found = ask(results(11_000))
    assert found.depends_on == ("price", "years")
    assert [(t.years, t.shape, t.rupees) for t in found.turns] == [
        (10, "below", 22_000),
        (15, "every", None),
    ]
    assert found.sentence == (
        "It depends on the battery. It pays only below Rs 22,000 per kWh if it lasts 10 years, and "
        "it can pay at every price we looked at if it lasts 15." + CAVEAT
    )


def test_each_end_of_the_lifetime_has_its_own_shape() -> None:
    assert ask(results(9000)).sentence == (
        "It depends on the battery. It pays at none of the prices we looked at if it lasts 10 "
        "years, and only below Rs 27,000 per kWh if it lasts 15." + CAVEAT
    )
    assert ask(results(12_000)).sentence == (
        "It depends on the battery. It pays only below Rs 24,000 per kWh if it lasts 10 years, and "
        "it can pay at every price we looked at if it lasts 15." + CAVEAT
    )
    wide = Range((1_000_000, 3_000_000), (10, 15), (100_000, 100_000), (0, 0))
    assert ask(results(9000), span=wide).sentence == (
        "It depends on the battery. It pays only below Rs 18,000 per kWh if it lasts 10 years, and "
        "below Rs 27,000 if it lasts 15." + CAVEAT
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


def test_a_single_offer() -> None:
    offer = SPAN.offer(2_500_000, 12)
    assert offer == Range((2_500_000, 2_500_000), (12, 12), SPAN.cycles, SPAN.interest, own=True)
    assert ask(results(10_417), span=offer).verdict == "yes"
    assert ask(results(10_416), span=offer).verdict == "no"
    assert SPAN.offer(2_500_000, 12, cycles=4000).cycles == (4000, 4000)


CAVEAT = (
    " That counts the battery alone, with no installation or inverter, and takes all of its stated "
    "size as usable."
)


def test_a_battery_that_can_pay_is_said_to_be_counted_in_its_favour() -> None:
    assert ask(results(15_001)).sentence.endswith(CAVEAT)
    assert ask(results(9000)).sentence.endswith(CAVEAT)
    # Close to paying, with something unknown: said only where the figures say that it can pay.
    assert ask(results(20_000, disputed=True)).sentence.endswith(CAVEAT)
    assert "installation" not in ask(results(5000, disputed=True)).sentence
    assert "installation" not in ask(results(100)).sentence


def test_a_lifetime_that_no_seller_promises_is_said() -> None:
    long = Range((2_000_000, 3_000_000), (5, 15), (100_000, 100_000), (0, 0))
    found = ask(results(9000), span=replace(long, longest_assumed=True))
    assert (
        "only below Rs 27,000 per kWh if it lasts 15, which no seller promises." in found.sentence
    )
    assert "promises" not in ask(results(9000), span=long).sentence


def test_a_visitors_offer_is_spoken_of_as_that_offer() -> None:
    offer = SPAN.offer(2_500_000, 5)
    assert (offer.price, offer.years, offer.own) == ((2_500_000, 2_500_000), (5, 5), True)
    taken = " That takes its price as the whole cost, and all of its stated size as usable."
    assert ask(results(30_000), span=offer).sentence == (
        "Yes. Over the 5 years of its warranty, this offer can pay for itself here." + taken
    )
    assert ask(results(100), span=offer).sentence == (
        "No. Over the 5 years of its warranty, this offer doesn't pay for itself here."
    )
    close = ask(results(30_000, missing=(gap("a tax"),)), span=offer)
    assert close.margin is not None and close.margin < 2
    assert close.sentence.startswith(
        "It depends on what isn't in this bill: a tax. As billed here, this offer can pay over the "
        "5 years of its warranty, but not if it saved"
    )
    used = Range((2_000_000, 3_000_000), (10, 15), (3000, 6000), (0, 1000)).offer(2_400_000, 10)
    found = ask(results(14_000, discharged_wh=2_500_000), span=used)
    assert found.turns == ()
    assert found.sentence == (
        "It depends on how many full charges it is rated for and on the interest rate, whether "
        "this offer pays for itself over the 10 years of its warranty." + taken
    )


def test_interest_and_cycles_are_named_when_they_matter() -> None:
    span = Range((2_000_000, 2_000_000), (10, 10), (3000, 6000), (0, 1000))
    found = ask(results(12_000, discharged_wh=2_500_000), span=span)
    assert found.depends_on == ("cycles", "interest")
    assert found.sentence == (
        "It depends on the battery. It can pay at every price we looked at if it lasts 10 years. "
        "It also depends on how many full charges it is rated for and on the interest rate."
        + CAVEAT
    )


def test_every_reading_has_to_agree() -> None:
    assert ask(results(16_000, "a"), results(20_000, "b")).verdict == "yes"
    assert ask(results(0, "a"), results(100, "b")).verdict == "no"
    found = ask(results(16_000, "a"), results(0, "b"))
    assert (found.verdict, found.depends_on) == ("depends", ("reading",))
    assert found.sentence == "It depends on how the solar rules are read." + CAVEAT


@pytest.mark.parametrize(
    ("saves", "margin", "verdict"),
    [
        # A "no": the closest point costs 20,000 / 3 = 6,666.67 rupees a year.
        (3333, Fraction(2_000_000, 999_900), "no"),
        (3334, Fraction(2_000_000, 1_000_200), "depends"),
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


def test_a_margin_of_exactly_two_stands() -> None:
    span = Range((2_000_000, 3_000_000), (10, 10), (100_000, 100_000), (0, 0))
    assert ask(results(5000, missing=(gap("a tax"),)), span=span).verdict == "no"
    assert ask(results(5001, missing=(gap("a tax"),)), span=span).verdict == "depends"


def test_a_no_that_stands_names_what_is_missing_and_the_margin() -> None:
    missing = (gap("Bihar's subsidy"), gap("electricity duty"))
    found = ask(results(2000, missing=missing))
    assert (found.verdict, found.missing) == ("no", ("Bihar's subsidy", "electricity duty"))
    assert found.sentence == (
        "No. A home battery doesn't pay for itself here, even at the lowest price and longest "
        "life we looked at. Not in this bill: Bihar's subsidy and electricity duty. The battery "
        "would have to save more than 3.3 times as much to pay."
    )


def test_a_yes_that_stands_says_how_far_the_saving_may_fall() -> None:
    found = ask(results(39_000, missing=(gap("a tax"),)))
    assert found.margin == Fraction(13, 5)
    assert found.sentence == (
        "Yes. A home battery can pay for itself here, at every price and lifetime we looked at. "
        "Not in this bill: a tax. It would still pay if it saved only 39% as much." + CAVEAT
    )


def test_a_battery_that_saves_nothing_has_no_margin_to_give() -> None:
    for saves in (0, -500):
        found = ask(results(saves, missing=(gap("a tax"),)))
        assert (found.verdict, found.margin) == ("no", None)
        assert found.sentence.endswith(
            "Not in this bill: a tax. As billed here, a battery doesn't lower the bill at all."
        )


def test_a_close_call_depends_on_what_is_missing() -> None:
    found = ask(results(5000, missing=(gap("a tax"),)))
    assert (found.verdict, found.figures, found.depends_on) == ("depends", "no", ("missing",))
    assert found.sentence == (
        "It depends on what isn't in this bill: a tax. As billed here, a battery doesn't pay, but "
        "it would only have to save more than 1.3 times as much."
    )
    found = ask(results(20_000, missing=(gap("a tax"),)))
    assert found.sentence == (
        "It depends on what isn't in this bill: a tax. As billed here, a battery can pay, but not "
        "if it saved 25% less." + CAVEAT
    )
    found = ask(results(6600, missing=(gap("a tax"),)))
    assert found.sentence.endswith("but it would only have to save a little more.")


def test_the_margin_is_the_closest_of_every_reading_and_run() -> None:
    found = ask(results(1000, "a"), results(4000, "b", (gap("a tax"),)))
    assert found.margin == Fraction(2_000_000, 1_200_000)
    assert found.verdict == "depends"


def test_a_disputed_rule_read_one_way_only_is_held_to_the_same_margin() -> None:
    billing = {"scheme": "kerala-2025-net-billing", "disputed": True}
    assert ask(results(100, **billing)).verdict == "no"  # type: ignore[arg-type]
    assert ask(results(100, **billing)).sentence.endswith(  # type: ignore[arg-type]
        "The solar rules used here are in dispute. The battery would have to save more than 10 "
        "times as much to pay."
    )
    found = ask(results(5000, **billing))  # type: ignore[arg-type]
    assert (found.verdict, found.depends_on) == ("depends", ("dispute",))
    assert found.sentence.startswith("It depends on solar rules that are in dispute. As billed")
    # With both sets of rules run, they are two readings and nothing is in dispute.
    old = results(16_000, "old", scheme="kerala-2020-net-metering", disputed=True)
    new = results(16_000, "new", scheme="kerala-2025-net-metering", disputed=True)
    assert ask(old, new).sentence.endswith("we looked at." + CAVEAT)


def test_with_nothing_unknown_a_close_answer_stands() -> None:
    found = ask(results(6000))
    assert (found.verdict, found.margin) == ("no", Fraction(2_000_000, 1_800_000))


def test_what_is_missing_is_still_named_beside_turning_points() -> None:
    found = ask(results(11_000, missing=(gap("a tax"),)))
    assert found.depends_on == ("price", "years")
    assert found.margin is None
    assert found.sentence.endswith("if it lasts 15. Also not in this bill: a tax." + CAVEAT)


def test_made_up_parts_are_said() -> None:
    found = ask(results(90_000), simulated=SIMULATED)
    assert found.sentence.startswith("With simulated household use and car sessions: yes. ")


@pytest.mark.parametrize(
    "bad",
    [
        {"price": (0, 1)},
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
    b = Results("b", {"do nothing": 1, "another": 1}, a.battery)
    with pytest.raises(ValueError, match="the same options"):
        ask(a, b)
    with pytest.raises(ValueError, match="no results"):
        ask()
    with pytest.raises(ValueError, match="with a battery"):
        ask(Results("a", a.without, ()))


def test_no_point_inside_the_range_contradicts_the_answer() -> None:
    rng = random.Random(11)
    for _ in range(2000):
        span = Range(
            *(tuple(sorted(rng.choices(values, k=2))) for values in VALUES)  # type: ignore[arg-type]
        )
        readings = [
            Results(
                str(n),
                {"do nothing": BASE, "charge the car later": BASE},
                tuple(
                    BatteryRun(BASE - rng.randrange(-100_000, 2_000_000), rng.randrange(4_000_000))
                    for _ in range(2)
                ),
            )
            for n in range(rng.randrange(1, 3))
        ]
        found = ask(*readings, span=span)

        def pays(one: Results, price: int, years: int, cycles: int, rate: int) -> bool:
            return any(
                BASE - run.cost
                > yearly_cost(price, CAPACITY, years, cycles, rate, run.discharged_wh)
                for run in one.battery
            )

        inside = [(low, rng.randint(low, high), high) for low, high in span.axes()]
        seen = {pays(one, *point) for one in readings for point in itertools.product(*inside)}
        assert found.figures == ("depends" if len(seen) > 1 else "yes" if True in seen else "no")
        for turn in found.turns:
            # No reading, however kind the rest, pays at the price that is given or above it.
            if turn.shape == "below":
                assert turn.rupees is not None
                assert not any(
                    pays(one, turn.rupees * 100, turn.years, span.cycles[1], span.interest[0])
                    for one in readings
                )
            if turn.shape == "never":
                assert not any(
                    pays(one, span.price[0], turn.years, span.cycles[1], span.interest[0])
                    for one in readings
                )
            if turn.shape == "every":
                assert any(
                    pays(one, span.price[1], turn.years, span.cycles[1], span.interest[0])
                    for one in readings
                )
        assert not re.search(r"\bbest\b", found.sentence)


VALUES = (
    range(500_000, 4_000_000, 50_000),
    range(5, 21),
    range(2000, 10_001, 500),
    range(0, 1501, 100),
)
