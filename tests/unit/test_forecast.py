"""The forecast versions that are not the naive one. The naive v1 (SameAsYesterday) is in
test_controller.py; this covers v2, the average of the past days.
"""

from datetime import datetime, timedelta

from pytest import approx

from batteryornot.forecast import AverageOfPastDays
from batteryornot.sim import CarView, View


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
        car=car,
        month_taken_wh=0,
        month_sent_wh=0,
        past=(),
    )


def feed(forecast: AverageOfPastDays, days: int, load: object, solar: object) -> datetime:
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
    # Each hour is seen on days 0, 1, 2 with a load that rises Rs 1000 Wh a day.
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
