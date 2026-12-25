"""The forecasts after the first one, which test_controller.py covers."""

import random
from collections.abc import Callable
from dataclasses import astuple
from datetime import datetime, timedelta

import pytest
from pytest import approx

from batteryornot.forecast import AverageOfPastDays, SimilarDays
from batteryornot.home import Battery, HomeYear, Session
from batteryornot.sim import CAR_W, Action, CarView, View, simulate
from batteryornot.steps import Ahead, CarStay


def view(now: datetime, load_wh: int, solar_wh: int, car: CarView | None = None) -> View:
    return View(
        now=now,
        minutes=60,
        load_wh=load_wh,
        solar_wh=solar_wh,
        grid=True,
        stored_wh=0,
        charge_most_wh=0,
        discharge_most_wh=0,
        capacity_wh=5000,
        into=950,
        car=car,
        month_taken_wh=0,
        month_sent_wh=0,
        past=(),
    )


def feed(
    forecast: AverageOfPastDays,
    days: int,
    load: Callable[[int, int], int],
    solar: Callable[[int, int], int],
) -> datetime:
    """See `days` whole days, hour by hour. `load`/`solar` map (day, hour) to Wh. Return the last
    step's time.
    """
    start = datetime(2026, 6, 1)
    now = start
    for day in range(days):
        for hour in range(24):
            now = start + timedelta(days=day, hours=hour)
            forecast.see(view(now, load(day, hour), solar(day, hour)))
    return now


def test_a_slot_is_the_average_over_the_days_seen_not_just_yesterday() -> None:
    forecast = AverageOfPastDays()
    # Each hour is seen on days 0, 1, 2 with a load that rises 1000 Wh a day.
    last = feed(forecast, 3, lambda d, h: 100 * h + 1000 * d, lambda d, h: 10 * h + 100 * d)
    steps, _ = forecast.ahead(view(last, 100 * 23 + 2000, 0), last + timedelta(hours=24))
    # The mean over days 0,1,2 of (100h + 1000d) is 100h + 1000 (yesterday alone would be +2000).
    for step in steps:
        assert step.load == approx((100 * step.start.hour + 1000) / 1000)
        assert step.solar == approx((10 * step.start.hour + 100) / 1000)


def test_steps_run_from_the_next_one_up_to_the_horizon() -> None:
    forecast = AverageOfPastDays()
    last = feed(forecast, 2, lambda d, h: 500, lambda d, h: 0)
    steps, _ = forecast.ahead(view(last, 500, 0), last + timedelta(hours=10))
    assert [s.start for s in steps] == [last + timedelta(hours=i) for i in range(1, 10)]


def test_an_unseen_slot_falls_back_to_the_current_load_and_no_solar() -> None:
    forecast = AverageOfPastDays()
    # See only a few hours, then forecast across a slot never observed.
    start = datetime(2026, 6, 1)
    for hour in range(3):
        forecast.see(view(start + timedelta(hours=hour), 700, 50))
    now = start + timedelta(hours=2)
    steps, _ = forecast.ahead(view(now, 640, 30), now + timedelta(hours=5))
    unseen = next(s for s in steps if s.start.hour not in (0, 1, 2))
    assert unseen.load == 640 / 1000
    assert unseen.solar == 0.0


def test_the_car_stay_repeats_daily_with_the_average_need() -> None:
    forecast = AverageOfPastDays()
    start = datetime(2026, 6, 1)
    now = start
    # Two evenings with a car: needs 4 kWh then 6 kWh, each plugged 19:00 to 07:00 next day.
    for day, need_wh in ((0, 4000), (1, 6000)):
        for hour in range(24):
            now = start + timedelta(days=day, hours=hour)
            car = None
            if hour >= 19:
                leaves = start + timedelta(days=day + 1, hours=7)
                car = CarView(need_wh=need_wh, leaves=leaves, most_wh=3000, must_wh=0)
            forecast.see(view(now, 500, 0, car))
    _, stays = forecast.ahead(view(now, 500, 0), now + timedelta(hours=30))
    assert stays, "a repeated stay was expected"
    for stay in stays:
        assert stay.need == 5.0  # (4 + 6) / 2
        assert stay.leave - stay.arrive == 12


def test_it_is_deterministic() -> None:
    def once() -> list[float]:
        forecast = AverageOfPastDays()
        last = feed(forecast, 3, lambda d, h: 100 * h + 7 * d, lambda d, h: h)
        steps, _ = forecast.ahead(view(last, 0, 0), last + timedelta(hours=20))
        return [s.load for s in steps]

    assert once() == once()


START = datetime(2026, 6, 1)
Stay = tuple[datetime, datetime, int]


def at(day: int, hour: int = 0) -> datetime:
    return START + timedelta(days=day, hours=hour)


def shown(
    until: datetime,
    load: Callable[[datetime], int] = lambda now: 500,
    stays: tuple[Stay, ...] = (),
    missing: tuple[datetime, ...] = (),
) -> tuple[SimilarDays, View]:
    """A forecast that has seen every hour from the start up to and including one."""
    forecast, now = SimilarDays(), START
    while True:
        car = next(
            (CarView(n, end, 3300, 0) for begin, end, n in stays if begin <= now < end), None
        )
        seen = view(now, load(now), load(now) // 10, car)
        if now not in missing:
            forecast.see(seen)
        if now == until:
            return forecast, seen
        now += timedelta(hours=1)


def test_the_last_seven_complete_days_are_averaged_and_no_older_one() -> None:
    def load(now: datetime) -> int:
        day = (now - START).days
        return 90_000 if day < 3 else 1000 * day + now.hour

    forecast, now = shown(at(10, 5), load)
    steps, _ = forecast.ahead(now, at(12))
    assert len(steps) == 42
    for step in steps:
        assert step.load == approx((6000 + step.start.hour) / 1000)
        assert step.solar == approx(step.load / 10, abs=1e-3)


def test_with_fewer_than_seven_complete_days_those_there_are_count() -> None:
    forecast, now = shown(at(2, 1), lambda now: 1000 * (1 + (now - START).days))
    steps, _ = forecast.ahead(now, at(3))
    assert {step.load for step in steps} == {1.5}


def test_the_first_day_repeats_the_present_load_without_sun_or_car() -> None:
    stay = (at(0, 8), at(0, 12), 4000)
    forecast, now = shown(at(0, 10), lambda now: 100 * (now.hour + 1), (stay,))
    steps, stays = forecast.ahead(now, at(2))
    assert {(step.load, step.solar) for step in steps} == {(1.1, 0.0)}
    assert stays == []


def test_a_day_with_a_missing_slot_is_left_out() -> None:
    forecast, now = shown(at(2), lambda now: 1000 * (1 + (now - START).days), missing=(at(1, 9),))
    steps, _ = forecast.ahead(now, at(3))
    assert {step.load for step in steps} == {1.0}


def test_the_current_day_changes_no_expected_load_or_sun() -> None:
    def other(now: datetime) -> int:
        return 9000 if now >= at(4) else 500

    (one, now), (two, changed) = shown(at(4, 15)), shown(at(4, 15), other)
    assert one.ahead(now, at(6)) == two.ahead(changed, at(6))


def test_need_arrival_and_departure_are_averaged_over_overnight_stays() -> None:
    stays = ((at(0, 18), at(1, 6), 4000), (at(1, 20), at(2, 8), 6000))
    forecast, now = shown(at(2, 10), stays=stays)
    _, expected = forecast.ahead(now, at(4))
    # Ten hours are over, so the next step is 11:00. 19:00 to 07:00 crosses midnight.
    assert [astuple(stay)[:3] for stay in expected] == [(8, 20, 5.0), (32, 44, 5.0)]


def test_arrivals_on_both_sides_of_midnight_average_to_midnight() -> None:
    stays = ((at(0, 23), at(1, 7), 4000), (at(2, 1), at(2, 9), 4000))
    forecast, now = shown(at(3, 12), stays=stays)
    _, expected = forecast.ahead(now, at(5))
    assert [now.now + timedelta(hours=1 + stay.arrive) for stay in expected] == [at(4)]


def test_no_stay_in_the_window_means_no_car() -> None:
    old = (at(0, 18), at(1, 6), 4000)
    forecast, now = shown(at(7, 12), stays=(old,))
    assert forecast.ahead(now, at(9))[1]
    forecast, now = shown(at(8, 12), stays=(old,))
    assert forecast.ahead(now, at(10))[1] == []


def test_a_stay_that_began_today_is_not_averaged_and_not_expected_twice() -> None:
    before = tuple((at(day, 19), at(day + 1, 7), 5000) for day in range(3))
    today = (at(3, 17), at(4, 6), 11_000)
    forecast, now = shown(at(3, 18), stays=(*before, today))
    _, [stay] = forecast.ahead(now, at(5))
    assert now.now + timedelta(hours=1 + stay.arrive) == at(4, 19)
    assert stay.need == 5.0


def test_a_car_that_came_and_left_early_is_not_expected_again_that_day() -> None:
    before = tuple((at(day, 19), at(day + 1, 7), 5000) for day in range(3))
    forecast, now = shown(at(3, 18), stays=(*before, (at(3, 16), at(3, 18), 3000)))
    _, [stay] = forecast.ahead(now, at(5))
    assert now.now + timedelta(hours=1 + stay.arrive) == at(4, 19)


def test_no_other_car_is_expected_on_a_day_when_one_has_come() -> None:
    """The car came at 05:00 and left at 06:00. The usual 19:00 is 14 hours later, but today."""
    before = tuple((at(day, 19), at(day + 1, 4), 5000) for day in range(3))
    for now_hour in (5, 6, 12, 18):
        forecast, now = shown(at(3, now_hour), stays=(*before, (at(3, 5), at(3, 6), 3000)))
        _, expected = forecast.ahead(now, at(5))
        assert [now.now + timedelta(hours=1 + stay.arrive) for stay in expected] == [at(4, 19)]


def test_yesterdays_car_does_not_stand_for_todays() -> None:
    stays = ((at(0, 12), at(0, 14), 4000), (at(1, 23), at(2, 1), 4000))
    forecast, now = shown(at(2, 3), stays=stays)
    _, expected = forecast.ahead(now, at(3))
    assert len(expected) == 1


@pytest.mark.parametrize("arrivals", [(18, 19), (17, 18)])
def test_an_arrival_between_two_steps_stays_the_same_all_day(arrivals: tuple[int, int]) -> None:
    stays = tuple((at(day, hour), at(day + 1, 6), 5000) for day, hour in enumerate(arrivals))
    told = set()
    for now_hour in range(7, 16):
        forecast, now = shown(at(2, now_hour), stays=stays)
        [stay] = forecast.ahead(now, at(3))[1]
        told.add((now.now + timedelta(hours=1 + stay.arrive), stay.leave - stay.arrive))
    # Halves go up: the later hour, and 11.5 or 12.5 hours to 12 or 13.
    assert told == {(at(2, arrivals[1]), 30 - arrivals[0])}


def test_an_arrival_goes_to_the_nearest_step() -> None:
    stays = ((at(0, 18), at(1, 6), 5000), (at(1, 19), at(2, 7), 5000), (at(2, 19), at(3, 7), 5000))
    forecast, now = shown(at(3, 8), stays=stays)
    [stay] = forecast.ahead(now, at(4))[1]
    assert now.now + timedelta(hours=1 + stay.arrive) == at(3, 19)


def test_expected_stays_of_more_than_a_day_do_not_overlap() -> None:
    forecast, now = shown(at(3, 2), stays=((at(0, 18), at(2, 6), 9000),))
    expected = forecast.ahead(now, at(6))[1]
    assert [(stay.arrive, stay.leave) for stay in expected] == [(15, 39), (39, 63), (63, 87)]


def test_an_expected_stay_has_time_for_its_need() -> None:
    stays = ((at(0, 18), at(0, 19), 9000), (at(1, 18), at(1, 20), 9000))
    forecast, now = shown(at(2, 1), stays=stays)
    for stay in forecast.ahead(now, at(5))[1]:
        assert stay.leave > stay.arrive
        assert 0 < stay.need <= CAR_W / 1000 * (stay.leave - stay.arrive)


@pytest.mark.parametrize("seed", range(20))
def test_expected_stays_can_be_met_and_the_future_stays_hidden(seed: int) -> None:
    rng = random.Random(seed)
    days, cut = 14, 24 * rng.randrange(1, 12) + rng.randrange(24)

    def home(later: int) -> HomeYear:
        cars, free = [], 0
        for day in range(days - 2):
            begin = max(free, day * 24 + (13 * day + seed) % 24)
            free = begin + 1 + (7 * day + seed) % 30
            need = 2000 + 500 * (day % 9)
            cars.append(Session(begin, free, need if begin <= cut else need + later))
        load = [300 + 37 * i % 900 + (later if i > cut else 0) for i in range(days * 24)]
        sun = [(500 + (later if i > cut else 0)) * (8 <= i % 24 < 16) for i in range(days * 24)]
        whole = (True,) * len(load)
        return HomeYear("x", START, 60, tuple(load), tuple(sun), tuple(cars), whole, ("all",))

    def told(one: HomeYear) -> list[tuple[list[Ahead], list[CarStay]]]:
        forecast, answers = SimilarDays(), []

        class Asks:
            def decide(self, seen: View) -> Action:
                forecast.see(seen)
                steps, stays = forecast.ahead(seen, seen.now + timedelta(days=3))
                answers.append((steps, stays))
                end = 0
                if seen.car:
                    end = (seen.car.leaves - seen.now) // timedelta(hours=1) - 1
                for stay in stays:
                    assert end <= stay.arrive < stay.leave
                    assert 0 < stay.need <= CAR_W / 1000 * (stay.leave - stay.arrive) + 1e-9
                    end = stay.leave
                return Action()

        simulate(one, Battery(5000, 2500), 3000, Asks())
        return answers

    assert told(home(0))[: cut + 1] == told(home(700))[: cut + 1]
