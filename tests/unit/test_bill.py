import json
import random
from calendar import monthrange
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from batteryornot.bill import Bank, Bill, Home, bill, rounded, settle, year
from batteryornot.meter import Readings, Step, day_bounds, read_meter
from batteryornot.tariff import Tariff, load, tariff_ids

FOLDER = Path(__file__).resolve().parents[1] / "fixtures" / "bills"
CASES = [
    (path.stem, case)
    for path in sorted(FOLDER.glob("*.json"))
    for case in json.loads(path.read_text("utf-8"))
]
SCHEMES = [(i, None) for i in tariff_ids()] + [
    (i, s.id) for i in tariff_ids() for s in load(i).solar
]


def paise(text: str) -> int:
    return round(float(text) * 100)


def reading(
    tariff: Tariff,
    imported: dict[str, float],
    exported: dict[str, float] | None = None,
    month: date = date(2026, 6, 1),
    peak_w: int = 1000,
) -> Readings:
    """Units in kWh, keyed by the start of the part of the day they fall in."""
    bounds = day_bounds(tariff)

    def split(units: dict[str, float]) -> tuple[int, ...]:
        by_start = {int(k[:2]) * 60 + int(k[3:]): round(v * 1000) for k, v in units.items()}
        assert set(by_start) <= set(bounds[:-1])
        return tuple(by_start.get(start, 0) for start in bounds[:-1])

    return Readings(month, bounds, split(imported), split(exported or {}), peak_w)


def home_of(case: dict[str, Any]) -> Home:
    given = dict(case["home"])
    contract = round(given.pop("contract_kw", 5) * 1000)
    return Home(contract_w=contract, solar_w=round(given.pop("solar_kw", 0) * 1000), **given)


@pytest.mark.parametrize(("tariff_id", "case"), CASES, ids=[f"{i}: {c['name']}" for i, c in CASES])
def test_hand_worked_bill(tariff_id: str, case: dict[str, Any]) -> None:
    tariff = load(tariff_id)
    readings = reading(
        tariff,
        case["imported"],
        case["exported"],
        date.fromisoformat(case["month"] + "-01"),
        round(case["peak_kw"] * 1000),
    )
    result = bill(readings, home_of(case), tariff, Bank(case["bank_wh"], paise(case["credit"])))
    moved = [line for line in result.lines if line.label == "Credit moved to the next bill"]
    assert [line.paise for line in result.lines if line not in moved] == [
        paise(amount) for amount in case["lines"]
    ]
    assert result.total == paise(case["total"])
    assert result.bank == Bank(case["bank_after_wh"], paise(case["credit_after"]))
    assert all(line.cite for line in result.lines)


def test_every_tariff_has_hand_worked_bills() -> None:
    assert all(sum(i == tariff_id for i, _ in CASES) >= 5 for tariff_id in tariff_ids())


def random_home(tariff_id: str, scheme: str | None, rng: random.Random) -> Home:
    return Home(
        phase=rng.choice(("single_phase", "three_phase")),
        contract_w=rng.randrange(1000, 12_000, 500),
        solar_w=rng.choice((2000, 3000, 5000)) if scheme else 0,
        scheme=scheme,
        prepaid=rng.random() < 0.5,
        urban=rng.random() < 0.5,
        on_time_of_day=rng.random() < 0.7,
    )


def random_reading(tariff: Tariff, rng: random.Random, *, solar: bool) -> Readings:
    bounds = day_bounds(tariff)
    top = rng.choice((5_000, 60_000, 150_000))
    parts = range(len(bounds) - 1)
    return Readings(
        date(2026, 6, 1),
        bounds,
        tuple(rng.randrange(top) for _ in parts),
        tuple(rng.randrange(top) if solar else 0 for _ in parts),
        rng.randrange(8000),
    )


def worth(result: Bill) -> int:
    """The total, less any credit moved to the next bill."""
    return result.total - result.bank.paise


@pytest.mark.parametrize(("tariff_id", "scheme"), SCHEMES)
def test_more_import_never_lowers_a_bill(tariff_id: str, scheme: str | None) -> None:
    tariff, rng = load(tariff_id), random.Random(1)
    for _ in range(300):
        home = replace(random_home(tariff_id, scheme, rng), prepaid=False)
        readings = random_reading(tariff, rng, solar=scheme is not None)
        bank = Bank(rng.randrange(90_000)) if scheme and "billing" not in scheme else Bank()
        part = rng.randrange(len(readings.imported))
        more = list(readings.imported)
        more[part] += rng.randrange(1, 40_000)
        before = bill(readings, home, tariff, bank)
        after = bill(replace(readings, imported=tuple(more)), home, tariff, bank)
        assert worth(after) >= worth(before)
        assert after.bank.wh <= before.bank.wh


@pytest.mark.parametrize(("tariff_id", "scheme"), SCHEMES)
def test_units_are_never_created(tariff_id: str, scheme: str | None) -> None:
    """Without scaling, what is billed less what is banked is what came in less what went out."""
    tariff, rng = load(tariff_id), random.Random(2)
    if scheme and "billing" in scheme:
        pytest.skip("exports are paid for, not netted")
    for _ in range(300):
        home = random_home(tariff_id, scheme, rng)
        if scheme:
            home = replace(home, solar_w=2000)
        readings = random_reading(tariff, rng, solar=scheme is not None)
        bank = Bank(rng.randrange(90_000)) if scheme else Bank()
        result = bill(readings, home, tariff, bank)
        flow = sum(readings.imported) - sum(readings.exported) - bank.wh
        lost = result.billed_wh - result.bank.wh - flow
        assert lost == 0 or (scheme == "kerala-2025-net-metering" and lost > 0)
        assert result.total >= 0


@pytest.mark.parametrize("tariff_id", tariff_ids())
def test_unused_solar_scheme_costs_only_the_meters(tariff_id: str) -> None:
    tariff, rng = load(tariff_id), random.Random(3)
    for scheme in tariff.solar:
        for _ in range(100):
            plain = replace(random_home(tariff_id, None, rng), on_time_of_day=False)
            readings = random_reading(tariff, rng, solar=False)
            solar = replace(plain, solar_w=3000, scheme=scheme.id)
            rents = sum(
                getattr(r, plain.phase) // 100 for r in tariff.meter_rent if r.only == "solar"
            )
            extra = bill(readings, solar, tariff).total - bill(readings, plain, tariff).total
            assert extra == rents


def steps(minutes: int, month: date = date(2026, 6, 1)) -> list[Step]:
    rng = random.Random(4)
    start = datetime(month.year, month.month, 1)
    hours = monthrange(month.year, month.month)[1] * 24
    energy = [(rng.randrange(0, 1200, 60), rng.randrange(0, 1200, 60)) for _ in range(hours)]
    pieces = 60 // minutes
    return [
        Step(start + timedelta(hours=h, minutes=minutes * k), minutes, i // pieces, o // pieces)
        for h, (i, o) in enumerate(energy)
        for k in range(pieces)
    ]


@pytest.mark.parametrize("tariff_id", tariff_ids())
@pytest.mark.parametrize("minutes", [30, 15, 5, 1])
def test_splitting_steps_changes_nothing(tariff_id: str, minutes: int) -> None:
    assert read_meter(steps(minutes), load(tariff_id)) == read_meter(steps(60), load(tariff_id))


def test_a_step_across_a_boundary_is_split_by_time() -> None:
    month = steps(60)
    month = [replace(s, imported=0, exported=0) for s in month]
    month[23] = replace(month[23], imported=1001)  # 23:00 to 24:00, and Kerala changes at 23:30
    readings = read_meter(month, load("kerala-lt1"))
    assert readings.bounds == (0, 360, 480, 1080, 1320, 1410, 1440)
    assert readings.imported == (0, 0, 0, 0, 500, 501)
    assert readings.peak_w == 1001


def test_missing_or_doubled_steps_are_refused() -> None:
    tariff, month = load("bihar-ds2"), steps(60)
    for bad in (month[1:], month[:-1], month[:50] + month[51:], [*month, month[7]], []):
        with pytest.raises(ValueError):
            read_meter(bad, tariff)


def test_dates_outside_the_tariff_are_refused() -> None:
    tariff = load("bihar-ds2")
    home = Home("single_phase", 3000)
    with pytest.raises(ValueError, match="does not cover March 2026"):
        bill(reading(tariff, {}, month=date(2026, 3, 1)), home, tariff)


def test_homes_and_schemes_must_fit() -> None:
    kerala = load("kerala-lt1")
    with pytest.raises(ValueError, match="needs a scheme"):
        Home("single_phase", 3000, solar_w=3000)
    with pytest.raises(ValueError, match="no solar scheme"):
        bill(reading(kerala, {}), Home("single_phase", 3000, 3000, "nowhere"), kerala)
    with pytest.raises(ValueError, match="does not allow"):
        big = Home("three_phase", 30_000, 25_000, "kerala-2025-net-metering")
        bill(reading(kerala, {}), big, kerala)
    with pytest.raises(ValueError, match="can't export"):
        bill(reading(kerala, {}, {"08:00": 1}), Home("single_phase", 3000), kerala)
    with pytest.raises(ValueError, match="another tariff"):
        bill(reading(load("bihar-ds2"), {}), Home("single_phase", 3000), kerala)


def test_a_bill_says_when_its_rule_is_not_settled() -> None:
    kerala, bihar = load("kerala-lt1"), load("bihar-ds2")
    solar = Home("single_phase", 3000, 3000, "kerala-2025-net-billing")
    assert bill(reading(kerala, {}), solar, kerala).rule == "disputed"
    assert bill(reading(kerala, {}), Home("single_phase", 3000), kerala).rule == "in_force"
    solar = replace(solar, scheme="bihar-2018-same-zone")
    result = bill(reading(bihar, {}), solar, bihar)
    assert result.rule == "unclear"
    assert "State subsidy in 2026-27" in result.missing


@pytest.mark.parametrize(
    ("tariff_id", "scheme", "bank", "amounts"),
    [
        ("kerala-lt1", "kerala-2025-net-metering", Bank(100_000), [-27_900]),
        ("kerala-lt1", "kerala-2020-net-metering", Bank(100_000), [0]),
        ("kerala-lt1", "kerala-2025-net-billing", Bank(0, 12_345), [-12_345]),
        ("bihar-ds2", "bihar-2018-same-zone", Bank(100_000), [0]),
        ("maharashtra-lt1b", "maharashtra-2019-net-metering", Bank(100_000), [0]),
        ("bihar-ds2", "bihar-2018-same-zone", Bank(), []),
    ],
)
def test_year_end(tariff_id: str, scheme: str, bank: Bank, amounts: list[int]) -> None:
    lines = settle(bank, Home("single_phase", 3000, 3000, scheme), load(tariff_id))
    assert [line.paise for line in lines] == amounts


def test_a_year_carries_units_and_settles_after_march() -> None:
    tariff = load("bihar-ds2")
    home = Home("single_phase", 3000, 3000, "bihar-2018-same-zone", on_time_of_day=True)
    first = reading(tariff, {}, {"09:00": 50}, date(2027, 2, 1))
    second = reading(tariff, {"09:00": 20}, {}, date(2027, 3, 1))
    result = year([first, second], home, tariff)
    assert [b.bank.wh for b in result.bills] == [50_000, 30_000]
    assert [line.label for line in result.settlements] == ["Unused units, lapsed"]
    assert (result.total, result.bank) == (2 * 24_000, Bank())
    with pytest.raises(ValueError, match="expected March 2027"):
        year([first, first], home, tariff)


def test_rounding_is_half_away_from_zero() -> None:
    assert [rounded(n, 10) for n in (4, 5, 14, 15, -5, -4)] == [0, 1, 1, 2, -1, 0]
