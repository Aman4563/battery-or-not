"""Reading the offers that give the range of price and life. The file here is invented."""

import json
from pathlib import Path
from typing import Any

import pytest

from batteryornot.answer import Range
from batteryornot.offers import read_range

TEXT = (Path(__file__).resolve().parents[1] / "fixtures" / "offers" / "invented.json").read_text(
    "utf-8"
)


def test_the_range_runs_over_the_offers_and_interest_from_nothing() -> None:
    assert read_range(TEXT) == Range((2_000_000, 3_100_050), (10, 15), (3000, 6000), (0, 1125))


@pytest.mark.parametrize(
    ("where", "change"),
    [
        ("offer", {"link": None}),
        ("offer", {"link": "a shop"}),
        ("offer", {"read_on": None}),
        ("offer", {"years": 0}),
        ("offer", {"cycles": 2.5}),
        ("offer", {"price_per_kwh": 20000}),
        ("offer", {"colour": "red"}),
        ("interest", {"link": None}),
        ("interest", {"percent": "11.255"}),
    ],
)
def test_an_offer_without_its_source_or_with_a_bad_value_is_refused(
    where: str, change: dict[str, Any]
) -> None:
    data = json.loads(TEXT)
    target = data["offers"][0] if where == "offer" else data["highest_interest"]
    target.update(change)
    with pytest.raises(ValueError):
        read_range(json.dumps(data))


def test_at_least_one_offer_is_needed() -> None:
    data = json.loads(TEXT) | {"offers": []}
    with pytest.raises(ValueError):
        read_range(json.dumps(data))
