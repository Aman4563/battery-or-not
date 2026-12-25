"""The range of price and life comes from the file of what sellers ask."""

import json
import re
from fractions import Fraction
from pathlib import Path
from typing import Any

import pytest

from batteryornot.answer import Range
from batteryornot.offers import FILE, read_offers

TEXT = FILE.read_text("utf-8")
FOUND = read_offers(TEXT)


def changed(where: str, change: dict[str, Any]) -> str:
    data = json.loads(TEXT)
    target = data["offers"][0] if where == "offer" else data[where]
    target.update(change)
    return json.dumps(data)


def test_the_range_comes_from_the_file() -> None:
    expected = Range((1_308_600, 2_207_000), (5, 15), (3000, 6000), (0, 865), longest_assumed=True)
    assert FOUND.range() == expected


def test_the_offers_without_tax_lie_inside_once_tax_is_added() -> None:
    low, high = FOUND.range().price
    others = [offer for offer in FOUND.offers if offer.gst != "included"]
    assert sorted(offer.gst for offer in others) == ["excluded"] * 3 + ["not stated"]
    for offer in others:
        assert low <= offer.price_per_kwh() <= high
        if offer.gst == "excluded":
            assert low <= offer.price_per_kwh() * (100 + FOUND.gst_percent) / 100 <= high


def test_every_offer_has_its_link_and_date() -> None:
    assert len(FOUND.offers) == 10
    assert len({offer.seller for offer in FOUND.offers}) == 8
    assert all(offer.link.startswith("https://") and offer.read_on for offer in FOUND.offers)
    assert FOUND.offers[0].price_per_kwh() == Fraction(6_699_900 * 100, 512)


def test_marketplace_listings_stay_in_the_file_and_out_of_the_ends() -> None:
    listed = [offer for offer in FOUND.offers if offer.marketplace]
    assert [(offer.warranty_years, offer.cycles) for offer in listed] == [(10, ()), (1, (2000,))]
    assert FOUND.marketplace_reason
    # Without the mark, their 1 year and 2,000 cycles would move the ends.
    data = json.loads(TEXT)
    for offer in data["offers"]:
        offer["marketplace"] = False
    moved = read_offers(json.dumps(data)).range()
    assert (moved.years, moved.cycles) == ((1, 15), (2000, 6000))


@pytest.mark.parametrize(
    ("where", "change"),
    [
        ("offer", {"link": "a shop"}),
        ("offer", {"read_on": None}),
        ("offer", {"warranty_years": 0}),
        ("offer", {"cycles": [2.5]}),
        ("offer", {"price": 66999}),
        ("offer", {"kwh": "0"}),
        ("offer", {"colour": "red"}),
        ("highest_interest", {"link": None}),
        ("highest_interest", {"percent": "8.655"}),
        ("longest_years", {"reason": ""}),
    ],
)
def test_an_offer_without_its_source_or_with_a_bad_value_is_refused(
    where: str, change: dict[str, Any]
) -> None:
    with pytest.raises(ValueError):
        read_offers(changed(where, change))


def test_an_offer_without_tax_does_not_move_the_ends_of_the_price() -> None:
    data = json.loads(TEXT)
    for offer in data["offers"]:
        if offer["gst"] != "included":
            offer["price"] = "1000"
    assert read_offers(json.dumps(data)).range().price == FOUND.range().price


def test_a_visitors_offer_takes_the_place_of_our_assumption_too() -> None:
    offer = FOUND.range().offer(1_500_000, 8)
    assert (offer.own, offer.longest_assumed, offer.years) == (True, False, (8, 8))


def test_the_range_on_the_public_page_is_the_one_in_the_file() -> None:
    page = (Path(__file__).resolve().parents[2] / "docs" / "answer.md").read_text("utf-8")
    rows = {
        cells[1].strip(): [float(re.sub(r"[^0-9.]", "", cell)) for cell in cells[2:4]]
        for cells in (line.split("|") for line in page.splitlines())
        if len(cells) > 4
        and cells[1].strip() in ("Price per kWh", "Years", "Full cycles", "Interest")
    }
    price, years, cycles, interest = FOUND.range().axes()
    assert rows == {
        "Price per kWh": [paise / 100 for paise in price],
        "Years": list(years),
        "Full cycles": list(cycles),
        "Interest": [rate / 100 for rate in interest],
    }
