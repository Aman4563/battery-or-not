"""Download hourly weather from NASA POWER. Nothing else in this package uses the network."""

import urllib.parse
import urllib.request
from datetime import date

from batteryornot.solar import SOURCES, Place

URL = "https://power.larc.nasa.gov/api/temporal/hourly/point"
PLACES = {
    "kerala": Place(9.93, 76.27),
    "bihar": Place(25.59, 85.14),
    "maharashtra": Place(18.52, 73.86),
}
CITIES = {"kerala": "Kochi", "bihar": "Patna", "maharashtra": "Pune"}
SUN_FROM = date(2020, 4, 1)
FIRST, LAST = "20200331", "20210401"
"""April 2020 to March 2021, with a day on each side for the change from UTC."""


def address(place: Place) -> str:
    asked = {
        "parameters": ",".join(SOURCES),
        "community": "RE",
        "longitude": place.longitude,
        "latitude": place.latitude,
        "start": FIRST,
        "end": LAST,
        "format": "JSON",
        "time-standard": "UTC",
    }
    return f"{URL}?{urllib.parse.urlencode(asked)}"


def fetch(place: Place) -> bytes:
    with urllib.request.urlopen(address(place), timeout=120) as reply:  # noqa: S310
        body: bytes = reply.read()
    return body
