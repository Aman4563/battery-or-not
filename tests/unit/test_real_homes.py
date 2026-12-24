"""Which months and homes are good enough, and which group each home is in. All data is made up."""

from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import datetime, timedelta

import pytest

from batteryornot.real_homes import (
    FEW_HOURS,
    LONG_GAP,
    NO_DONOR,
    NO_USE,
    SALT,
    Dropped,
    Groups,
    HomeLoad,
    Reading,
    dropped_by_reason,
    groups,
    home_load,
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


def loaded(change: Change = lambda r: r, *, minutes: int = 30) -> HomeLoad:
    found = home_load(readings(change, minutes=minutes))
    assert isinstance(found, HomeLoad)
    return found


def hour(day: int, at: int) -> int:
    """The place of an hour in the year. Day 0 is 1 April."""
    return day * 24 + at


def on(day: int, *hours: int) -> Callable[[Reading], bool]:
    return lambda r: (
        r.start.date() == (APRIL + timedelta(days=day)).date() and r.start.hour in hours
    )


def per_day(r: Reading) -> Reading:
    """Every half hour uses ten Wh for each day since the start, plus ten."""
    return replace(r, wh=10.0 * ((r.start - APRIL).days + 1))


def test_a_whole_year_is_taken_as_it_is() -> None:
    found = loaded(per_day)
    assert found.load == tuple(20 * (i // 24 + 1) for i in range(365 * 24))
    assert all(found.grid)
    assert (found.filled, found.assumed_on, found.off_ignored, found.on_lost) == (0, 0, 0, 0)


def test_a_bad_hour_is_the_average_of_the_nearest_good_day_on_each_side() -> None:
    gone = (on(10, 7), on(11, 7), on(12, 7))
    found = loaded(lambda r: None if any(g(r) for g in gone) else per_day(r))
    # Days 9 and 13 used 200 and 280 Wh. A filled hour is never copied on.
    assert [found.load[hour(d, 7)] for d in (9, 10, 11, 12, 13)] == [200, 240, 240, 240, 280]
    assert found.filled == 3
    assert found.filled_share == 3 / (365 * 24)


@pytest.mark.parametrize(("day", "donor"), [(0, 1), (364, 363)])
def test_at_the_ends_of_the_year_one_side_is_enough(day: int, donor: int) -> None:
    found = loaded(lambda r: None if on(day, 7)(r) else per_day(r))
    assert found.load[hour(day, 7)] == 20 * (donor + 1)


def test_the_first_day_can_be_copied_from() -> None:
    found = loaded(lambda r: None if on(1, 7)(r) else per_day(r))
    assert found.load[hour(1, 7)] == (20 + 60) / 2


def test_only_good_minutes_decide_whether_a_good_hour_is_a_cut() -> None:
    """24 minutes off and 21 on are good. The last 15 have the supply on but no value."""

    def change(r: Reading) -> Reading:
        if not on(10, 7)(r):
            return r
        dark, blank = r.start.minute < 24, r.start.minute >= 45
        return replace(r, wh=None if dark or blank else 20.0, supply=not dark)

    found = loaded(change, minutes=3)
    assert not found.grid[hour(10, 7)]
    assert (found.on_lost, found.load[hour(10, 7)]) == (21, 140)


def test_a_cut_hour_is_never_copied_into_a_bad_one() -> None:
    def change(r: Reading) -> Reading | None:
        if on(10, 7)(r):
            return None
        return replace(r, wh=0.0, supply=False) if on(9, 7)(r) or on(11, 7)(r) else per_day(r)

    found = loaded(change)
    assert found.load[hour(10, 7)] == (180 + 260) / 2
    assert [found.load[hour(d, 7)] for d in (9, 11)] == [0, 0]


def test_a_bad_hour_with_nothing_to_copy_drops_the_home() -> None:
    def change(r: Reading) -> Reading | None:
        if r.start.hour != 7:
            return r
        return None if on(100, 7)(r) else replace(r, wh=0.0, supply=False)

    assert home_load(readings(change)) == Dropped(frozenset({NO_DONOR}))
    assert usable_months(readings(change)) == set(YEAR)
    assert not is_usable_home(readings(change))


def test_recorded_supply_is_used_for_a_bad_hour() -> None:
    def change(r: Reading) -> Reading | None:
        if on(10, 7)(r):  # The supply was off for the half that was recorded.
            return replace(r, wh=None, supply=False) if r.start.minute == 0 else None
        return replace(r, wh=None, supply=True) if on(11, 7)(r) else per_day(r)

    found = loaded(change)
    assert not found.grid[hour(10, 7)]
    assert found.grid[hour(11, 7)]
    assert (found.filled, found.assumed_on) == (2, 0)


def test_missing_supply_counts_as_on_and_is_counted() -> None:
    def change(r: Reading) -> Reading | None:
        return None if on(10, 7)(r) else replace(r, supply=None) if on(20, 8, 9)(r) else r

    found = loaded(change)
    assert all(found.grid)
    assert (found.filled, found.assumed_on) == (1, 3)


@pytest.mark.parametrize(("kept", "wh"), [(45, 400), (57, 400), (60, 400)])
def test_an_hour_with_some_minutes_missing_is_scaled_up(kept: int, wh: int) -> None:
    def change(r: Reading) -> Reading | None:
        r = replace(r, wh=20.0)
        return None if on(10, 7)(r) and r.start.minute >= kept else r

    found = loaded(change, minutes=3)
    assert found.load[hour(10, 7)] == wh
    assert found.filled == 0


@pytest.mark.parametrize(("off", "cut"), [(30, False), (33, True)])
def test_a_cut_hour_is_off_for_more_than_half_and_is_not_scaled(off: int, cut: bool) -> None:
    def change(r: Reading) -> Reading:
        dark = on(10, 7)(r) and r.start.minute < off
        return replace(r, wh=None, supply=False) if dark else replace(r, wh=20.0)

    found = loaded(change, minutes=3)
    assert found.grid[hour(10, 7)] is not cut
    assert found.load[hour(10, 7)] == 20 * (60 - off) // 3
    assert (found.off_ignored, found.on_lost) == ((0, 60 - off) if cut else (off, 0))


def test_a_cut_hour_with_minutes_missing_is_not_scaled() -> None:
    def change(r: Reading) -> Reading | None:
        if not on(10, 7)(r):
            return replace(r, wh=20.0)
        if r.start.minute >= 48:
            return None
        return replace(r, wh=None, supply=False) if r.start.minute < 30 else replace(r, wh=20.0)

    found = loaded(change, minutes=3)
    assert not found.grid[hour(10, 7)]
    assert found.load[hour(10, 7)] == 6 * 20
    assert (found.on_lost, found.filled) == (18, 0)


def test_dropped_homes_are_counted_by_every_reason() -> None:
    gone = {datetime(2020, 6, 1) + timedelta(hours=9 * i) for i in range(73)}
    homes = {
        "fine": readings(),
        "gap": readings(without(datetime(2020, 7, 5), 25)),
        "empty": readings(lambda r: replace(r, wh=0.0) if r.start.month == 5 else r),
        "sparse": readings(lambda r: None if r.start.replace(minute=0) in gone else r),
        "nothing": [],
    }
    found = {name: home_load(home) for name, home in homes.items()}
    assert isinstance(found["fine"], HomeLoad)
    assert found["nothing"] == Dropped(frozenset({FEW_HOURS, LONG_GAP}))
    assert dropped_by_reason(found.values()) == {LONG_GAP: 2, NO_USE: 1, FEW_HOURS: 2}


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
