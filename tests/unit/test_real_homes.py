"""Which months and homes are good enough, and which group each home is in. All data is made up."""

from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import datetime, timedelta

import pytest

from batteryornot.real_homes import (
    SALT,
    Groups,
    Reading,
    groups,
    is_usable_home,
    usable_months,
)

APRIL = datetime(2020, 4, 1)
YEAR = [(2020, month) for month in range(4, 13)] + [(2021, month) for month in range(1, 4)]
Change = Callable[[Reading], Reading | None]


def readings(change: Change = lambda r: r, *, days: int = 365, minutes: int = 30) -> list[Reading]:
    """A made-up meter. A change may alter a reading, or drop it with None."""
    count = days * 24 * 60 // minutes
    plain = (Reading(APRIL + timedelta(minutes=minutes * i), minutes, 200.0) for i in range(count))
    return [found for one in plain if (found := change(one))]


def without(start: datetime, hours: int) -> Change:
    end = start + timedelta(hours=hours)
    return lambda r: None if start <= r.start < end else r


def test_a_whole_year_is_usable() -> None:
    assert usable_months(readings()) == set(YEAR)
    assert is_usable_home(readings())


def test_one_bad_month_makes_the_home_unusable() -> None:
    bad = readings(without(datetime(2020, 7, 5), 25))
    assert usable_months(bad) == set(YEAR) - {(2020, 7)}
    assert not is_usable_home(bad)


def test_no_readings_give_no_months() -> None:
    assert usable_months([]) == set()


@pytest.mark.parametrize(("hours", "fine"), [(24, True), (25, False)])
def test_a_gap_may_last_a_day(hours: int, fine: bool) -> None:
    assert ((2020, 7) in usable_months(readings(without(datetime(2020, 7, 5), hours)))) is fine


def test_a_long_gap_over_a_month_end_spoils_both_months() -> None:
    gap = readings(without(datetime(2020, 7, 31, 12), 25))
    assert usable_months(gap) == set(YEAR) - {(2020, 7), (2020, 8)}


@pytest.mark.parametrize(("lost", "fine"), [(72, True), (73, False)])
def test_nine_hours_in_ten_must_be_good(lost: int, fine: bool) -> None:
    """June has 720 hours. The lost ones are spread out, so no gap is long."""
    gone = {datetime(2020, 6, 1) + timedelta(hours=9 * i) for i in range(lost)}
    found = usable_months(readings(lambda r: None if r.start.replace(minute=0) in gone else r))
    assert ((2020, 6) in found) is fine


@pytest.mark.parametrize(("kept", "fine"), [(45, True), (42, False)])
def test_an_hour_needs_three_quarters_of_its_minutes(kept: int, fine: bool) -> None:
    some = readings(lambda r: r if r.start.minute < kept else None, days=30, minutes=3)
    assert ((2020, 4) in usable_months(some)) is fine


@pytest.mark.parametrize("wh", [None, -1.0, float("nan"), float("inf")])
def test_a_value_that_cannot_be_is_no_reading(wh: float | None) -> None:
    broken = readings(lambda r: replace(r, wh=wh) if r.start.month == 5 else r)
    assert usable_months(broken) == set(YEAR) - {(2020, 5)}


def test_a_power_cut_is_not_a_gap() -> None:
    def cut(r: Reading) -> Reading:
        dark = datetime(2020, 5, 3) <= r.start < datetime(2020, 5, 6)
        return replace(r, wh=None, supply=False) if dark else r

    assert is_usable_home(readings(cut))


def test_use_during_a_power_cut_is_a_fault() -> None:
    odd = readings(lambda r: replace(r, supply=False) if r.start.month == 5 else r)
    assert (2020, 5) not in usable_months(odd)


def test_a_month_without_any_use_may_be_a_dead_meter() -> None:
    dead = readings(lambda r: replace(r, wh=0.0) if r.start.month == 5 else r)
    assert usable_months(dead) == set(YEAR) - {(2020, 5)}


def test_little_use_and_much_use_are_judged_alike() -> None:
    for wh in (0.1, 9000.0):
        assert is_usable_home(readings(lambda r, wh=wh: replace(r, wh=wh)))  # type: ignore[misc]


def test_a_reading_that_came_twice_counts_once() -> None:
    once = readings()
    assert is_usable_home(once + once)


def test_readings_that_disagree_or_overlap_count_as_none() -> None:
    once = readings()
    may = [r for r in once if r.start.month == 5]
    other = [replace(r, wh=300.0) for r in may]
    late = [replace(r, start=r.start + timedelta(minutes=10), minutes=20) for r in may]
    for extra in (other, late):
        assert usable_months(once + extra) == set(YEAR) - {(2020, 5)}


def test_order_and_other_years_do_not_matter() -> None:
    before = [replace(r, start=r.start - timedelta(days=400)) for r in readings(days=30)]
    assert usable_months([*reversed(readings()), *before]) == set(YEAR)


@pytest.mark.parametrize(
    ("start", "minutes"),
    [(APRIL + timedelta(seconds=5), 3), (APRIL + timedelta(minutes=58), 3), (APRIL, 0)],
)
def test_the_reader_must_hand_over_whole_minutes_within_one_hour(
    start: datetime, minutes: int
) -> None:
    with pytest.raises(ValueError, match="within one hour"):
        usable_months([Reading(start, minutes, 1.0)])


PINNED = (("m7", "m6", "m2", "m8", "m0", "m9"), ("m1", "m3"), ("m5", "m4"))
CITIES = {f"m{i}": "Mathura" for i in range(46)} | {f"b{i}": "Bareilly" for i in range(47)}


def parts(found: Groups) -> Iterator[tuple[str, ...]]:
    yield from (found.tuning, found.validation, found.test)


def test_every_home_is_in_one_group_and_each_city_is_shared_out() -> None:
    found = groups(CITIES)
    assert sorted(home for part in parts(found) for home in part) == sorted(CITIES)
    assert [len(part) for part in parts(found)] == [57, 18, 18]
    for part, each in zip(parts(found), ((28, 29), (9, 9), (9, 9)), strict=True):
        assert (
            tuple(sum(CITIES[home] == c for home in part) for c in ("Mathura", "Bareilly")) == each
        )


def test_the_order_that_homes_are_given_in_changes_nothing() -> None:
    assert groups(dict(reversed(CITIES.items()))) == groups(CITIES)


def test_the_groups_and_the_salt_are_fixed() -> None:
    """If this fails, homes have moved between groups. That must never happen by accident."""
    assert SALT == "battery-or-not, real homes, 2026-12-24"
    found = groups({f"m{i}": "Mathura" for i in range(10)})
    assert (found.tuning, found.validation, found.test) == PINNED


def test_new_names_do_not_show_the_meter() -> None:
    found = groups(CITIES)
    assert len(set(found.names.values())) == len(CITIES)
    assert sorted(found.names.values()) == [f"home-{i:03}" for i in range(1, 94)]


def test_fewer_than_thirty_homes_are_case_studies() -> None:
    assert groups(dict(list(CITIES.items())[:29])).case_studies
    assert not groups(dict(list(CITIES.items())[:30])).case_studies
