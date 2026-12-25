"""Hand-worked cases for reading the meter, carrying a bank and settling it. TypeScript runs the
same files.
"""

import json
from calendar import monthrange
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from test_bill import home_of, paise, reading

from batteryornot.bill import Bank, Choices, settle, year
from batteryornot.meter import Step, read_meter
from batteryornot.tariff import load

FOLDER = Path(__file__).resolve().parents[1] / "fixtures" / "year"


def cases(name: str) -> list[Any]:
    found = json.loads((FOLDER / f"{name}.json").read_text("utf-8"))
    return [pytest.param(case, id=case["name"]) for case in found]


@pytest.mark.parametrize("case", cases("year-end"))
def test_hand_worked_year_end(case: dict[str, Any]) -> None:
    lines = settle(
        Bank(case["bank_wh"], paise(case["credit"])),
        home_of(case),
        load(case["tariff"]),
        Choices(**case.get("choices", {})),
    )
    assert [line.paise for line in lines] == [paise(amount) for amount in case["lines"]]
    assert all(line.cite for line in lines)


@pytest.mark.parametrize("case", cases("two-months"))
def test_hand_worked_months_with_a_bank(case: dict[str, Any]) -> None:
    tariff = load(case["tariff"])
    months = [
        reading(tariff, m["imported"], m["exported"], date.fromisoformat(m["month"] + "-01"))
        for m in case["months"]
    ]
    result = year(months, home_of(case), tariff)
    assert [b.total for b in result.bills] == [paise(a) for a in case["bills"]]
    assert [b.bank.wh for b in result.bills] == case["banks_wh"]
    assert [line.paise for line in result.settlements] == [paise(a) for a in case["settlements"]]
    assert (result.total, result.bank) == (paise(case["total"]), Bank())


def month_of_steps(case: dict[str, Any]) -> list[Step]:
    """Every step of the month, with nothing in it but what the case lists."""
    first, minutes = datetime.fromisoformat(case["month"] + "-01"), case["minutes"]
    count = monthrange(first.year, first.month)[1] * 24 * 60 // minutes
    listed = {
        first.replace(day=s["day"], hour=int(s["at"][:2]), minute=int(s["at"][3:])): s
        for s in case["steps"]
    }
    steps = []
    for index in range(count):
        at = first + timedelta(minutes=minutes * index)
        given = listed.pop(at, {})
        steps.append(Step(at, minutes, given.get("imported", 0), given.get("exported", 0)))
    assert not listed
    return steps


@pytest.mark.parametrize("case", cases("meter"))
def test_hand_worked_meter_reading(case: dict[str, Any]) -> None:
    found = read_meter(month_of_steps(case), load(case["tariff"]))
    for name, amounts in (("imported", found.imported), ("exported", found.exported)):
        parts = zip(found.bounds, amounts, strict=False)
        by_start = {f"{b // 60:02}:{b % 60:02}": a for b, a in parts if a}
        assert by_start == case[name]
    assert found.peak_w == case["peak_w"]
