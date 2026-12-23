"""Estimate what a rooftop solar plant makes from hourly weather.

Weather is from NASA POWER: sunlight on level ground, air temperature and wind. NASA also gives the
direct and scattered parts of sunlight, but at the places we checked they add up to 5% to 8% less
than its total. So the total is split here with the published Erbs formula.

The panels face the equator at a fixed tilt. One fixed loss stands for wiring, the
inverter, dirt and mismatch. Shading and ageing are not counted.
"""

import json
import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

SOURCES = ("ALLSKY_SFC_SW_DWN", "T2M", "WS10M")
LOSS = 0.14
"""Wiring, inverter, dirt and mismatch together. The default used by PVGIS."""
PER_DEGREE = 0.004
"""Output lost for each degree the cells are above 25 C."""
GROUND = 0.2
"""Share of sunlight that the ground reflects."""


@dataclass(frozen=True)
class Hour:
    """Weather for the hour that begins at start (UTC). Sunlight is in Wh per square metre of level
    ground, temperature in C and wind in metres a second.
    """

    start: datetime
    level: float
    air: float
    wind: float


@dataclass(frozen=True)
class Place:
    latitude: float
    longitude: float


def read_power(text: str | bytes) -> tuple[Place, list[Hour]]:
    """Read an hourly NASA POWER file in UTC. A missing value is an error."""
    data = json.loads(text)
    if data["header"]["time_standard"] != "UTC":
        raise ValueError("the file must be in UTC")
    longitude, latitude = data["geometry"]["coordinates"][:2]
    columns = [data["properties"]["parameter"][name] for name in SOURCES]
    hours = []
    for key in sorted(columns[0]):
        values = [column[key] for column in columns]
        if data["header"]["fill_value"] in values:
            raise ValueError(f"missing weather at {key}")
        hours.append(Hour(datetime.strptime(key, "%Y%m%d%H").replace(tzinfo=UTC), *values))
    return Place(latitude, longitude), hours


def sun(place: Place, at: datetime) -> tuple[float, float]:
    """The sun's height above the horizon, and its bearing clockwise from north, in radians.

    The short formulas published by NOAA, good to a fraction of a degree.
    """
    day = at.timetuple().tm_yday
    minutes = at.hour * 60 + at.minute + at.second / 60
    turn = 2 * math.pi / 365 * (day - 1 + (minutes / 60 - 12) / 24)
    equation = 229.18 * (
        0.000075
        + 0.001868 * math.cos(turn)
        - 0.032077 * math.sin(turn)
        - 0.014615 * math.cos(2 * turn)
        - 0.040849 * math.sin(2 * turn)
    )
    tilt = (
        0.006918
        - 0.399912 * math.cos(turn)
        + 0.070257 * math.sin(turn)
        - 0.006758 * math.cos(2 * turn)
        + 0.000907 * math.sin(2 * turn)
        - 0.002697 * math.cos(3 * turn)
        + 0.00148 * math.sin(3 * turn)
    )
    angle = math.radians((minutes + equation + 4 * place.longitude) / 4 - 180)
    latitude = math.radians(place.latitude)
    height = math.asin(
        math.sin(latitude) * math.sin(tilt) + math.cos(latitude) * math.cos(tilt) * math.cos(angle)
    )
    east = -math.cos(tilt) * math.sin(angle)
    north = math.sin(tilt) * math.cos(latitude) - math.cos(tilt) * math.sin(latitude) * math.cos(
        angle
    )
    return height, math.atan2(east, north) % (2 * math.pi)


def scattered_share(level: float, height: float, day: int) -> float:
    """The share of sunlight that comes from the whole sky and not straight from the sun (Erbs)."""
    above = 1361 * (1 + 0.033 * math.cos(2 * math.pi * day / 365)) * math.sin(height)
    clear = min(level / above, 1.0)
    if clear <= 0.22:
        return 1 - 0.09 * clear
    if clear <= 0.8:
        return 0.9511 - 0.1604 * clear + 4.388 * clear**2 - 16.638 * clear**3 + 12.336 * clear**4
    return 0.165


LOW_SUN = math.radians(3)
"""Below this height all light counts as scattered. Dividing by a tiny height would blow up."""


def on_panel(place: Place, hour: Hour, tilt: float) -> float:
    """Sunlight on the panels in Wh per square metre."""
    middle = hour.start + timedelta(minutes=30)
    height, bearing = sun(place, middle)
    facing = math.pi if place.latitude >= 0 else 0.0
    share, straight = 1.0, 0.0
    if height > LOW_SUN:
        share = scattered_share(hour.level, height, middle.timetuple().tm_yday)
        angle = math.sin(height) * math.cos(tilt) + math.cos(height) * math.sin(tilt) * math.cos(
            bearing - facing
        )
        straight = max(angle, 0.0) / math.sin(height)
    direct = hour.level * (1 - share) * straight
    scattered = hour.level * share * (1 + math.cos(tilt)) / 2
    ground = hour.level * GROUND * (1 - math.cos(tilt)) / 2
    return direct + scattered + ground


def output(place: Place, hours: Sequence[Hour], plant_w: int) -> list[int]:
    """Energy made in each hour, in Wh, for a plant tilted at its latitude."""
    tilt = math.radians(abs(place.latitude))
    made = []
    for hour in hours:
        light = on_panel(place, hour, tilt)
        # Cell temperature from the published Faiman model, with its usual open-rack values.
        cell = hour.air + light / (25 + 6.84 * hour.wind)
        share = light / 1000 * (1 - PER_DEGREE * (cell - 25)) * (1 - LOSS)
        made.append(min(max(round(plant_w * share), 0), plant_w))
    return made
