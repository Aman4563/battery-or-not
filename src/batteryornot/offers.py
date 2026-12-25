"""What sellers ask for a home battery, and the range of price and life that follows from it."""

from datetime import date
from fractions import Fraction
from pathlib import Path
from typing import Literal

from pydantic import Field

from batteryornot.answer import Range
from batteryornot.bill import rounded
from batteryornot.tariff import Model, parse_rate

FILE = Path(__file__).with_name("what_sellers_ask.json")


class Seen(Model):
    link: str = Field(pattern=r"^https://")
    read_on: date


class Offer(Seen):
    seller: str
    model: str
    kwh: str
    """Nominal capacity. No seller states the usable capacity."""
    kwh_basis: str
    price: str
    """Rupees, as shown."""
    gst: Literal["included", "excluded", "not stated"]
    price_words: str
    warranty_years: int | None = Field(ge=1, strict=True)
    warranty_words: str
    cycles: tuple[int, ...]
    """Full cycles that the page claims. No seller warrants them."""
    cycle_words: str | None
    marketplace: bool

    def price_per_kwh(self) -> Fraction:
        """Paise for each nominal kWh."""
        return Fraction(parse_rate(self.price), parse_rate(self.kwh)) * 100


class Longest(Model):
    years: int = Field(ge=1, strict=True)
    reason: str = Field(min_length=1)


class Interest(Seen):
    percent: str
    what: str


class Offers(Model):
    title: str
    note: str
    gst_percent: int
    marketplace_reason: str
    longest_years: Longest
    highest_interest: Interest
    offers: tuple[Offer, ...] = Field(min_length=1)

    def range(self) -> Range:
        """Prices are those that include tax. Years and cycles leave out marketplace listings."""
        taxed = [offer.price_per_kwh() for offer in self.offers if offer.gst == "included"]
        own = [offer for offer in self.offers if not offer.marketplace]
        shortest = min(offer.warranty_years for offer in own if offer.warranty_years)
        cycles = [claimed for offer in own for claimed in offer.cycles]
        return Range(
            (_to_rupee(min(taxed)), _to_rupee(max(taxed))),
            (shortest, self.longest_years.years),
            (min(cycles), max(cycles)),
            (0, _in_hundredths(self.highest_interest.percent)),
            longest_assumed=True,
        )


def _to_rupee(paise: Fraction) -> int:
    return rounded(paise.numerator, paise.denominator * 100) * 100


def _in_hundredths(value: str) -> int:
    """A number with at most two decimals, in hundredths."""
    hundredths, rest = divmod(parse_rate(value), 100)
    if rest:
        raise ValueError(f"{value} has more than two decimals")
    return hundredths


def read_offers(text: str | bytes) -> Offers:
    found = Offers.model_validate_json(text)
    _in_hundredths(found.highest_interest.percent)
    if any(parse_rate(offer.kwh) <= 0 for offer in found.offers):
        raise ValueError("an offer needs a capacity")
    return found
