"""The range of a battery's price and life, from offers that each have a link and a date.

No offers are in the package yet.
"""

from datetime import date

from pydantic import Field

from batteryornot.answer import Range
from batteryornot.tariff import Model, parse_rate


class Seen(Model):
    link: str = Field(pattern=r"^https://")
    read_on: date


class Offer(Seen):
    price_per_kwh: str
    """Rupees for each kWh of usable capacity."""
    years: int = Field(ge=1, strict=True)
    cycles: int = Field(ge=1, strict=True)
    """Full charges and discharges that it is rated for."""


class Interest(Seen):
    percent: str
    """The highest yearly interest to look at, with at most two decimals."""


class Offers(Model):
    note: str = ""
    offers: tuple[Offer, ...] = Field(min_length=1)
    highest_interest: Interest


def _in_hundredths(value: str) -> int:
    """A number with at most two decimals, in hundredths."""
    hundredths, rest = divmod(parse_rate(value), 100)
    if rest:
        raise ValueError(f"{value} has more than two decimals")
    return hundredths


def read_range(text: str | bytes) -> Range:
    found = Offers.model_validate_json(text)
    prices = [_in_hundredths(offer.price_per_kwh) for offer in found.offers]
    years = [offer.years for offer in found.offers]
    cycles = [offer.cycles for offer in found.offers]
    return Range(
        (min(prices), max(prices)),
        (min(years), max(years)),
        (min(cycles), max(cycles)),
        (0, _in_hundredths(found.highest_interest.percent)),
    )
