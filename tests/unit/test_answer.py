"""The one sentence about a battery. Every amount here is invented to reach a case."""

import random
import re
from typing import Any

import pytest

from batteryornot.answer import Answer, Results, answer
from batteryornot.home import SIMULATED
from batteryornot.tariff import Missing, load

PRICES = (6_000_000, 9_000_000, 12_000_000)
LIVES = (5, 10, 15)


def gap(item: str, *, flips: bool = True, above: int | None = None) -> Missing:
    return Missing(
        item=item,
        about="other",
        why="not found",
        could_change_answer=flips,
        above_load_kw=above,
        searched_on="2026-12-23",  # type: ignore[arg-type]
    )


def grid(
    saves: int, prices: tuple[int, ...] = PRICES, lives: tuple[int, ...] = LIVES, base: int = 0
) -> tuple[tuple[int, ...], ...]:
    """A battery that saves `saves` a year and costs its price spread evenly over its life."""
    return tuple(tuple(base - saves + price // life for life in lives) for price in prices)


def results(
    saves: int,
    name: str = "one",
    prices: tuple[int, ...] = PRICES,
    lives: tuple[int, ...] = LIVES,
    missing: tuple[Missing, ...] = (),
    *,
    car_later: int = 1_000_000,
    scheme: str | None = None,
    disputed: bool = False,
) -> Results:
    without = {"do nothing": 1_000_000, "charge the car later": car_later}
    battery = {"store spare sun": grid(saves, prices, lives, car_later)}
    return Results(name, without, battery, missing, scheme, disputed)


def ask(*readings: Results, **more: Any) -> Answer:
    given: dict[str, Any] = {"prices": PRICES, "lives": LIVES, "contract_w": 5000}
    return answer(readings, **(given | more))


def test_yes_at_every_price_and_life() -> None:
    # The dearest yearly price is 12,000,000 / 5 = 2,400,000.
    found = ask(results(2_400_001))
    assert (found.verdict, found.figures, found.depends_on, found.turns) == ("yes", "yes", (), ())
    assert found.sentence == (
        "Yes, a home battery pays for itself on this tariff at every battery price and lifetime "
        "checked."
    )


def test_a_tie_does_not_pay() -> None:
    assert ask(results(2_400_000)).verdict == "depends"
    # The cheapest yearly price is 6,000,000 / 15 = 400,000.
    found = ask(results(400_000))
    assert (found.verdict, found.turns) == ("no", ())
    assert found.sentence == (
        "No, a home battery does not pay for itself on this tariff at any battery price or "
        "lifetime checked."
    )
    assert ask(results(400_001)).verdict == "depends"


def test_one_corner_is_enough_to_depend() -> None:
    for saves, expected in ((400_001, "depends"), (2_400_000, "depends"), (2_400_001, "yes")):
        assert ask(results(saves)).verdict == expected


def test_turning_points_lie_between_neighbouring_values() -> None:
    found = ask(results(1_000_000))
    assert found.depends_on == ("price", "life")
    prices = {(t.at, t.low, t.high) for t in found.turns if t.along == "price"}
    # At 5 years a battery pays below 5,000,000, so never. At 10 years it pays below 10,000,000.
    assert prices == {(10, 9_000_000, 12_000_000)}
    lives = {(t.at, t.low, t.high) for t in found.turns if t.along == "life"}
    assert lives == {(6_000_000, 5, 10), (9_000_000, 5, 10), (12_000_000, 10, 15)}
    assert found.sentence == (
        "It depends on the battery's price and lifetime: at a lifetime of 10 years the turning "
        "point is between Rs 90,000 and Rs 120,000, and it differs elsewhere in the range; at a "
        "price of Rs 90,000 the turning point is between 5 and 10 years, and it differs elsewhere "
        "in the range."
    )


def test_one_turning_point_is_given_only_where_the_whole_range_shares_it() -> None:
    prices, lives = (8_000_000, 9_000_000, 10_000_000), (10,)
    found = answer(
        [results(850_000, prices=prices, lives=lives)],
        prices=prices,
        lives=lives,
        contract_w=5000,
    )
    assert found.sentence == (
        "It depends on the battery's price: the turning point is between Rs 80,000 and Rs 90,000."
    )


def test_a_point_that_holds_under_one_reading_only_says_so() -> None:
    prices, lives = (8_000_000, 9_000_000, 10_000_000), (10,)
    readings = [results(850_000, "a", prices, lives), results(2_000_000, "b", prices, lives)]
    found = answer(readings, prices=prices, lives=lives, contract_w=5000)
    assert found.sentence == (
        "It depends on the battery's price (under one way to read the rules at a lifetime of 10 "
        "years the turning point is between Rs 80,000 and Rs 90,000, and it differs elsewhere in "
        "the range), and on how the solar rules are read."
    )


def test_an_answer_that_changes_twice_is_not_given_as_one_point() -> None:
    odd = Results(
        "one",
        {"do nothing": 100, "charge the car later": 100},
        {"a": ((90,), (110,), (90,))},
    )
    found = answer([odd], prices=PRICES, lives=(5,), contract_w=5000)
    assert found.sentence == (
        "It depends on the battery's price: at a lifetime of 5 years the answer changes more than "
        "once between Rs 60,000 and Rs 120,000."
    )


def test_just_before_and_after_a_turning_point() -> None:
    # At 10 years, a saving of 900,000 turns at a price of exactly 9,000,000.
    prices = (8_999_990, 9_000_000, 9_000_010)
    readings = [results(900_000, prices=prices, lives=(10,))]
    found = answer(readings, prices=prices, lives=(10,), contract_w=5000)
    assert [(t.low, t.high) for t in found.turns] == [(8_999_990, 9_000_000)]
    assert found.depends_on == ("price",)
    for price, expected in zip(prices, ("yes", "no", "no"), strict=True):
        one = [results(900_000, prices=(price,), lives=(10,))]
        assert answer(one, prices=(price,), lives=(10,), contract_w=5000).verdict == expected


def test_a_change_in_the_middle_of_the_range_is_found() -> None:
    """Rules are tuned on other homes, so costs need not fall or rise evenly with the price."""
    odd = Results(
        "one",
        {"do nothing": 100, "charge the car later": 100},
        {"a": ((90, 90, 90), (110, 110, 110), (90, 90, 90))},
    )
    found = ask(odd)
    assert found.verdict == "depends"
    assert [(t.low, t.high) for t in found.turns if t.at == 5] == [
        (6_000_000, 9_000_000),
        (9_000_000, 12_000_000),
    ]


def test_moving_the_car_is_part_of_what_a_battery_must_beat() -> None:
    reading = Results(
        "one",
        {"do nothing": 1000, "charge the car later": 500},
        {"a": ((600,) * 3,) * 3},
    )
    found = ask(reading)
    assert found.verdict == "no"
    assert found.sentence.endswith(
        "lifetime checked, but changing how the car charges does lower the cost."
    )


def test_the_best_of_each_side_is_compared() -> None:
    reading = Results(
        "one",
        {"do nothing": 900, "charge the car later": 500, "spread the car": 700},
        {"a": ((600,) * 3,) * 3, "b": ((499,) * 3,) * 3},
    )
    assert ask(reading).verdict == "yes"


def test_doing_nothing_alone_is_not_enough_to_compare_with() -> None:
    for without in ({}, {"do nothing": 1}):
        with pytest.raises(ValueError, match="more than doing nothing"):
            ask(Results("one", without, {"a": grid(0)}))


def test_it_holds_under_every_reading_or_depends_on_them() -> None:
    assert ask(results(2_500_000, "a"), results(3_000_000, "b")).verdict == "yes"
    assert ask(results(0, "a"), results(100, "b")).verdict == "no"
    found = ask(results(2_500_000, "a"), results(0, "b"))
    assert (found.verdict, found.depends_on) == ("depends", ("reading",))
    assert found.sentence == "It depends on how the solar rules are read."


def test_readings_that_cross_still_depend_on_the_reading() -> None:
    found = ask(results(1_000_000, "a"), results(1_300_000, "b"))
    assert found.depends_on == ("price", "life", "reading")


def test_an_item_that_could_flip_it_is_named_and_stops_a_yes() -> None:
    subsidy, small, rebate = (
        gap("State subsidy"),
        gap("Big homes", above=10),
        gap("Rebate", flips=False),
    )
    missing = (subsidy, small, rebate)
    found = ask(results(9_000_000, missing=missing))
    assert (found.verdict, found.figures, found.missing) == ("depends", "yes", ("State subsidy",))
    assert found.depends_on == ("missing",)
    assert found.sentence == "It depends on what the bill leaves out: State subsidy."
    assert ask(results(9_000_000, missing=missing), contract_w=10_000).missing == ("State subsidy",)
    over = ask(results(9_000_000, missing=missing), contract_w=10_001)
    assert over.missing == ("State subsidy", "Big homes")


def test_items_from_every_reading_are_named_once() -> None:
    a, b = gap("A"), gap("B")
    found = ask(results(0, "one", missing=(a,)), results(0, "two", missing=(a, b)))
    assert found.missing == ("A", "B")
    assert found.sentence == "It depends on what the bill leaves out: A; B."


def test_missing_items_and_price_are_both_said() -> None:
    found = ask(results(1_000_000, missing=(gap("Duty"),)))
    assert found.sentence == (
        "It depends on the battery's price and lifetime (in the bills as they are, at a lifetime "
        "of 10 years the turning point is between Rs 90,000 and Rs 120,000, and it differs "
        "elsewhere in the range; at a price of Rs 90,000 the turning point is between 5 and 10 "
        "years, and it differs elsewhere in the range), and on what the bill leaves out: Duty."
    )


def test_a_disputed_rule_that_was_read_one_way_only_stops_a_yes() -> None:
    billing = results(9_000_000, scheme="kerala-2025-net-billing", disputed=True)
    found = ask(billing)
    assert (found.verdict, found.figures, found.depends_on) == ("depends", "yes", ("dispute",))
    assert found.sentence == "It depends on solar rules that are in dispute."
    # With both sets of rules run, the sentence may hold.
    old = results(9_000_000, "old", scheme="kerala-2020-net-metering", disputed=True)
    new = results(9_000_000, "new", scheme="kerala-2025-net-metering", disputed=True)
    assert ask(old, new).verdict == "yes"


def test_made_up_parts_are_said() -> None:
    found = ask(results(9_000_000), simulated=SIMULATED)
    assert found.sentence.startswith("With simulated household use and car sessions: yes, ")


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"prices": ()}, "at least one price"),
        ({"lives": ()}, "at least one price"),
        ({"prices": (2, 1, 3)}, "rise"),
        ({"lives": (5, 5, 6)}, "rise"),
        ({"prices": PRICES[:2]}, "every price and lifetime"),
        ({"lives": LIVES[:2]}, "every price and lifetime"),
    ],
)
def test_bad_ranges_are_refused(change: dict[str, Any], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        ask(results(1), **change)


def test_every_reading_needs_every_option() -> None:
    a = results(1, "a")
    b = Results("b", {"do nothing": 1, "charge the car later": 1}, {"other": grid(1)})
    with pytest.raises(ValueError, match="the same options"):
        ask(a, b)
    with pytest.raises(ValueError, match="no results"):
        ask()
    with pytest.raises(ValueError, match="with a battery"):
        ask(Results("a", a.without, {}))


def check_points(
    found: Answer, readings: int, prices: tuple[int, ...], lives: tuple[int, ...]
) -> None:
    """A point that the sentence gives must be true of the table."""
    money = r"Rs (\d[\d,]*(?:\.\d+)?)"
    shapes: tuple[tuple[str, str, int], ...] = (
        ("price", rf"between {money} and {money}", len(lives)),
        ("life", r"between (\d+) and (\d+) years", len(prices)),
    )
    for along, between, others in shapes:
        turns = [t for t in found.turns if t.along == along]

        def number(text: str, along: str = along) -> int:
            value = float(text.replace(",", ""))
            return round(value * 100) if along == "price" else int(value)

        for clause in re.split(r"[:;(]", found.sentence):
            match = re.search(rf"(at a .*? )?the turning point is {between}", clause)
            if not match:
                continue
            given = number(match[2]), number(match[3])
            if match[1] is None:
                # One point for the whole range: every line changes there, and only there.
                assert [(t.low, t.high) for t in turns] == [given] * (readings * others)
            else:
                assert given in {(t.low, t.high) for t in turns}


def test_random_ranges_match_a_plain_count() -> None:
    rng = random.Random(11)
    real = [g for i in ("bihar-ds2", "kerala-lt1", "maharashtra-lt1b") for g in load(i).missing]
    for _ in range(3000):
        prices = tuple(sorted(rng.sample(range(1, 50), rng.randrange(1, 5))))
        lives = tuple(sorted(rng.sample(range(1, 30), rng.randrange(1, 5))))
        level = rng.choice((0, 50, 100))  # Often all on one side.
        readings = []
        for n in range(rng.randrange(1, 4)):
            without = {"do nothing": 100, "charge the car later": rng.randrange(90, 101)}
            battery = {
                o: tuple(tuple(level + rng.randrange(0, 60) for _ in lives) for _ in prices)
                for o in ("a", "b")
            }
            missing = tuple(rng.sample(real, rng.randrange(0, 2)))
            readings.append(Results(str(n), without, battery, missing))
        contract = rng.choice((5000, 15_000))
        found = answer(readings, prices=prices, lives=lives, contract_w=contract)
        pays = {
            (r.reading, i, j): min(g[i][j] for g in r.battery.values()) < min(r.without.values())
            for r in readings
            for i in range(len(prices))
            for j in range(len(lives))
        }
        figures = "yes" if all(pays.values()) else "depends" if any(pays.values()) else "no"
        named = {
            g.item
            for r in readings
            for g in r.missing
            if g.could_change_answer and contract > (g.above_load_kw or 0) * 1000
        }
        assert found.figures == figures
        assert set(found.missing) == named
        assert found.verdict == ("depends" if named else figures)
        assert all(item in found.sentence for item in named)
        changes = sum(
            pays[r.reading, i, j] != pays[r.reading, i + 1, j]
            for r in readings
            for i in range(len(prices) - 1)
            for j in range(len(lives))
        ) + sum(
            pays[r.reading, i, j] != pays[r.reading, i, j + 1]
            for r in readings
            for i in range(len(prices))
            for j in range(len(lives) - 1)
        )
        assert len(found.turns) == changes
        for turn in found.turns:
            values, others = (prices, lives) if turn.along == "price" else (lives, prices)
            low, at = values.index(turn.low), others.index(turn.at)
            assert values[low + 1] == turn.high
            ends = [(low, at), (low + 1, at)]
            if turn.along == "life":
                ends = [(j, i) for i, j in ends]
            assert pays[turn.reading, *ends[0]] != pays[turn.reading, *ends[1]]
        check_points(found, len(readings), prices, lives)
