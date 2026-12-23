import json
import math
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import pytest

from batteryornot.home import local_hours, simulated_home, sun_year
from batteryornot.solar import Hour, Place, on_panel, output, read_power, scattered_share, sun
from batteryornot.weather import address

KOCHI = Place(9.93, 76.27)


def height_and_bearing(place: Place, at: datetime) -> tuple[float, float]:
    height, bearing = sun(place, at.replace(tzinfo=UTC))
    return math.degrees(height), math.degrees(bearing)


def test_the_sun_is_where_it_should_be() -> None:
    # On the equinox the noon sun stands at 90 degrees less the latitude. At 76.27 E, solar noon is
    # 5 h 5 min before 12:00 UTC, and the sun runs about 7 minutes late in March.
    noon = datetime(2025, 3, 20, 7, 2)
    height, bearing = height_and_bearing(KOCHI, noon)
    assert height == pytest.approx(90 - 9.93, abs=0.7)
    assert bearing == pytest.approx(180, abs=3)
    # Six hours before noon it rises due east, and six hours after noon it sets due west.
    for hours, side in ((-6, 90), (6, 270)):
        height, bearing = height_and_bearing(KOCHI, noon + timedelta(hours=hours))
        assert height == pytest.approx(0, abs=1)
        assert bearing == pytest.approx(side, abs=1)
    # At midsummer it stands overhead on the tropic, and 46.9 degrees lower at midwinter.
    tropic = Place(23.44, 0)
    assert height_and_bearing(tropic, datetime(2025, 6, 21, 12, 2))[0] == pytest.approx(90, abs=0.7)
    low = height_and_bearing(tropic, datetime(2025, 12, 21, 11, 58))[0]
    assert low == pytest.approx(43.1, abs=0.5)


def test_scattered_share_follows_the_published_curve() -> None:
    above = 1361 * (1 + 0.033 * math.cos(2 * math.pi * 80 / 365))
    shares = [scattered_share(above * k, math.pi / 2, 80) for k in (0.1, 0.5, 0.9)]
    assert shares == pytest.approx([0.991, 0.6592, 0.165], abs=1e-3)


def hour(level: float, air: float = 25, wind: float = 1, at: int = 7) -> Hour:
    return Hour(datetime(2025, 3, 20, at, tzinfo=UTC), level, air, wind)


def test_output_reacts_to_weather_as_a_panel_does() -> None:
    def made(one: Hour) -> int:
        return output(KOCHI, [one], 1000)[0]

    assert made(hour(0)) == 0
    assert made(hour(900)) > made(hour(500)) > 0
    assert made(hour(900, air=40)) < made(hour(900, air=20))
    assert made(hour(900, wind=8)) > made(hour(900, wind=0))
    assert made(hour(5000)) == 1000
    assert 0.6 < made(hour(1000)) / 1000 < 0.86


def test_level_panels_get_level_sunlight() -> None:
    assert on_panel(KOCHI, hour(700), 0) == pytest.approx(700)


def test_output_by_hand() -> None:
    # At the equator the panels lie level. Air this cold keeps the cells at 25 C, so only the fixed
    # loss of 14% is left: 800 x 0.86.
    air = 25 - 800 / (25 + 6.84)
    assert output(Place(0, 76.27), [hour(800, air=air)], 1000) == [688]


def test_the_sun_is_taken_at_the_middle_of_the_hour() -> None:
    # On this day and at this place the sun is highest at 12:30 UTC. The hours from 08:00 and from
    # 16:00 are then the same distance from noon.
    def light(at: int) -> float:
        one = Hour(datetime(2025, 12, 21, at, tzinfo=UTC), 200.0, 20.0, 2.0)
        return on_panel(Place(25.59, -8.0), one, math.radians(25.59))

    assert light(8) == pytest.approx(light(16), rel=0.01)
    assert light(9) == pytest.approx(light(15), rel=0.01)
    assert light(8) > 1.02 * light(9)


@pytest.mark.parametrize("north", [1, -1])
def test_panels_face_the_winter_sun_at_noon(north: int) -> None:
    """At 25.59 degrees in winter the noon sun is 41 degrees up. Panels at that tilt meet it at
    sin(41 + 25.59) = 0.918 and level ones at sin(41) = 0.656.
    """
    day = datetime(2025, 12 if north > 0 else 6, 21, 6, tzinfo=UTC)
    place = Place(north * 25.59, 85.14)
    one = Hour(day, 550.0, 20.0, 2.0)
    share = scattered_share(550.0, math.radians(41), day.timetuple().tm_yday)
    tilt = math.radians(25.59)
    by_hand = 550 * (
        (1 - share) * 0.918 / 0.656 + share * (1 + math.cos(tilt)) / 2 + 0.1 * (1 - math.cos(tilt))
    )
    assert on_panel(place, one, tilt) == pytest.approx(by_hand, rel=0.02)
    level = output(Place(0.0, 85.14), [one], 1000)[0]
    assert output(place, [one], 1000)[0] > 1.1 * level


def test_a_low_sun_does_not_blow_up() -> None:
    for at in range(24):
        assert on_panel(KOCHI, hour(30, at=at), math.radians(10)) < 60


def power_file(hours: int, *, fill: bool = False, standard: str = "UTC") -> str:
    start = datetime(2020, 3, 31)
    keys = [(start + timedelta(hours=h)).strftime("%Y%m%d%H") for h in range(hours)]
    level = {k: 600.0 if 2 <= int(k[-2:]) < 12 else 0.0 for k in keys}
    if fill:
        level[keys[5]] = -999.0
    flat = {"T2M": dict.fromkeys(keys, 30.0), "WS10M": dict.fromkeys(keys, 2.0)}
    return json.dumps(
        {
            "header": {"time_standard": standard, "fill_value": -999.0},
            "geometry": {"coordinates": [76.27, 9.93, 5.0]},
            "properties": {"parameter": {"ALLSKY_SFC_SW_DWN": level, **flat}},
        }
    )


def test_weather_files_are_checked() -> None:
    place, hours = read_power(power_file(48))
    assert place == KOCHI
    assert len(hours) == 48
    assert hours[3] == Hour(datetime(2020, 3, 31, 3, tzinfo=UTC), 600.0, 30.0, 2.0)
    with pytest.raises(ValueError, match="missing weather"):
        read_power(power_file(48, fill=True))
    with pytest.raises(ValueError, match="UTC"):
        read_power(power_file(48, standard="LST"))


def test_half_hour_offset_keeps_every_unit() -> None:
    assert local_hours([10, 20, 31, 0], 330) == [15, 25, 16]
    assert local_hours([1, 2, 3], 120) == [1, 2, 3]
    amounts = [(i * 7919) % 1000 for i in range(500)]
    shifted = local_hours(amounts, 330)
    assert sum(shifted) == sum(amounts) - amounts[0] // 2 - (amounts[-1] - amounts[-1] // 2)


def test_a_year_starts_at_local_midnight_and_covers_365_days() -> None:
    place, hours = read_power(power_file(24 * 367))
    made, air = sun_year(place, hours, date(2020, 4, 1))
    assert len(made) == len(air) == 8760
    # Sunlight from 02:00 to 12:00 UTC is 07:30 to 17:30 in India.
    lit = [h for h in range(24) if made[h]]
    assert lit == list(range(7, 18))
    assert made[7] < made[8] and made[17] < made[16]
    # This year from April holds a 29 February.
    leap = [replace(h, start=h.start + timedelta(days=3 * 365)) for h in hours]
    leap += [replace(leap[-1], start=leap[-1].start + timedelta(hours=i + 1)) for i in range(24)]
    assert len(sun_year(place, leap, date(2023, 4, 1))[0]) == 366 * 24
    with pytest.raises(ValueError, match="does not cover"):
        sun_year(place, hours[: 24 * 200], date(2020, 4, 1))


def test_made_up_homes_say_so_and_can_be_made_again() -> None:
    sun, air = [0] * 8760, [30.0] * 8760
    one, again, other = (simulated_home(n, date(2026, 4, 1), sun, air) for n in ("a", "a", "b"))
    assert one == again
    assert one.load != other.load
    assert one.simulated == ("household use", "car sessions")
    assert 800 < sum(one.load) / 1000 < 9000


def test_the_weather_request_carries_only_a_place_and_dates() -> None:
    assert address(KOCHI) == (
        "https://power.larc.nasa.gov/api/temporal/hourly/point?parameters=ALLSKY_SFC_SW_DWN%2CT2M"
        "%2CWS10M&community=RE&longitude=76.27&latitude=9.93&start=20200331&end=20210401"
        "&format=JSON&time-standard=UTC"
    )
