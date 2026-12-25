import json
import random
from calendar import monthrange
from dataclasses import asdict, replace
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from batteryornot.bill import Bank, Bill, Choices, Home, bill, rounded, settle, ways, year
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
    generated: float | None = None,
) -> Readings:
    """Units in kWh, keyed by the start of the part of the day they fall in."""
    bounds = day_bounds(tariff)

    def split(units: dict[str, float]) -> tuple[int, ...]:
        by_start = {int(k[:2]) * 60 + int(k[3:]): round(v * 1000) for k, v in units.items()}
        assert set(by_start) <= set(bounds[:-1])
        return tuple(by_start.get(start, 0) for start in bounds[:-1])

    made = None if generated is None else round(generated * 1000)
    return Readings(month, bounds, split(imported), split(exported or {}), peak_w, made)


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
        case.get("generated"),
    )
    bank = Bank(case["bank_wh"], paise(case["credit"]))
    result = bill(readings, home_of(case), tariff, bank, Choices(**case.get("choices", {})))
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
    big = rng.random() < 0.4
    phase: Any = "three_phase" if big else rng.choice(("single_phase", "three_phase"))
    contract = rng.randrange(12_000, 20_000, 500) if big else rng.randrange(5000, 12_000, 500)
    return Home(
        phase=phase,
        contract_w=contract,
        solar_w=(12_000 if big else rng.choice((2000, 3000, 5000))) if scheme else 0,
        scheme=scheme,
        prepaid=rng.random() < 0.5,
        urban=rng.random() < 0.5,
        on_time_of_day=tariff_id == "bihar-ds2" or rng.random() < 0.7,
        earlier_solar=rng.random() < 0.5,
    )


def random_choices(rng: random.Random) -> Choices:
    order: Any = rng.choice(("dear", "cheap"))
    support: Any = rng.choice(("billed", "not_yet"))
    return Choices(cancel_first=order, grid_support=support)


def random_reading(tariff: Tariff, rng: random.Random, *, solar: bool) -> Readings:
    bounds = day_bounds(tariff)
    top = rng.choice((5_000, 60_000, 150_000))
    parts = range(len(bounds) - 1)
    exported = tuple(rng.randrange(top) if solar else 0 for _ in parts)
    return Readings(
        date(2026, 6, 1),
        bounds,
        tuple(rng.randrange(top) for _ in parts),
        exported,
        rng.randrange(8000),
        sum(exported) + (rng.randrange(top) if solar else 0),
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
        choices = random_choices(rng)
        part = rng.randrange(len(readings.imported))
        more = list(readings.imported)
        more[part] += rng.randrange(1, 40_000)
        before = bill(readings, home, tariff, bank, choices)
        after = bill(replace(readings, imported=tuple(more)), home, tariff, bank, choices)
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
        choices = replace(random_choices(rng), grid_support="billed")
        readings = random_reading(tariff, rng, solar=scheme is not None)
        bank = Bank(rng.randrange(90_000)) if scheme else Bank()
        result = bill(readings, home, tariff, bank, choices)
        flow = sum(readings.imported) - sum(readings.exported) - bank.wh
        lost = result.billed_wh - result.bank.wh - flow
        assert lost == 0 or (scheme == "kerala-2025-net-metering" and lost > 0)
        assert result.total >= 0


@pytest.mark.parametrize("tariff_id", tariff_ids())
def test_unused_solar_scheme_costs_only_the_meters(tariff_id: str) -> None:
    tariff, rng = load(tariff_id), random.Random(3)
    for scheme in tariff.solar:
        for _ in range(100):
            by_time = tariff_id == "bihar-ds2"
            plain = replace(random_home(tariff_id, None, rng), on_time_of_day=by_time)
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
    with pytest.raises(ValueError, match="can't export"):
        bill(reading(kerala, {}, {"08:00": 1}), Home("single_phase", 3000), kerala)
    with pytest.raises(ValueError, match="another tariff"):
        bill(reading(load("bihar-ds2"), {}), Home("single_phase", 3000), kerala)


def test_a_bill_says_when_its_rule_is_not_settled() -> None:
    kerala, bihar = load("kerala-lt1"), load("bihar-ds2")
    solar = Home("single_phase", 3000, 3000, "kerala-2025-net-billing")
    assert bill(reading(kerala, {}, generated=0), solar, kerala).rule == "disputed"
    assert bill(reading(kerala, {}), Home("single_phase", 3000), kerala).rule == "in_force"
    solar = replace(solar, scheme="bihar-2018-same-zone", on_time_of_day=True)
    result = bill(reading(bihar, {}), solar, bihar)
    assert result.rule == "unclear"
    assert {(gap.about, gap.could_change_answer) for gap in result.missing} == {
        ("subsidy", True),
        ("duty", True),
        ("other", True),
        ("other", False),
    }


@pytest.mark.parametrize(
    ("tariff_id", "phase", "kw", "plant", "scheme", "month", "message"),
    [
        ("kerala-lt1", "single_phase", 5, 3, "kerala-2025-net-metering", 5, "starts on"),
        ("kerala-lt1", "three_phase", 30, 25, "kerala-2025-net-metering", 6, "up to 20 kW"),
        ("kerala-lt1", "three_phase", 30, 21, "kerala-2020-net-metering", 6, "up to 20 kW"),
        ("kerala-lt1", "three_phase", 40, 10, "kerala-2020-net-metering", 6, "a load of up to 20"),
        ("kerala-lt1", "single_phase", 10, 6, "kerala-2020-net-metering", 6, "single-phase"),
        ("kerala-lt1", "single_phase", 3, 4, "kerala-2025-net-billing", 6, "larger than"),
        ("bihar-ds2", "single_phase", 3, 20, "bihar-2018-any-hour", 6, "larger than"),
        ("bihar-ds2", "single_phase", 3, 0.5, "bihar-2018-same-zone", 6, "at least 1 kW"),
        ("maharashtra-lt1b", "single_phase", 3, 4, "maharashtra-2019-net-metering", 6, "larger"),
    ],
)
def test_a_scheme_refuses_homes_it_is_not_for(
    tariff_id: str, phase: Any, kw: float, plant: float, scheme: str, month: int, message: str
) -> None:
    tariff = load(tariff_id)
    home = Home(phase, round(kw * 1000), round(plant * 1000), scheme, on_time_of_day=True)
    when = date(2025, 12, 1) if month == 5 else date(2026, 6, 1)
    with pytest.raises(ValueError, match=message):
        bill(reading(tariff, {}, month=when, generated=0), home, tariff)
    with pytest.raises(ValueError, match=message):
        ways(home, tariff, when)


def test_sizes_at_the_limit_are_allowed() -> None:
    kerala, bihar = load("kerala-lt1"), load("bihar-ds2")
    edge = Home("three_phase", 20_000, 20_000, "kerala-2020-net-metering")
    assert bill(reading(kerala, {}, generated=0), edge, kerala).total
    first = reading(kerala, {}, month=date(2026, 1, 1), generated=0)
    assert bill(first, replace(edge, scheme="kerala-2025-net-metering"), kerala).total
    assert bill(
        reading(kerala, {}, generated=0), replace(edge, phase="single_phase", solar_w=5000), kerala
    ).total
    assert bill(
        reading(bihar, {}),
        Home("single_phase", 3000, 3000, "bihar-2018-any-hour", on_time_of_day=True),
        bihar,
    ).total


def test_a_bill_is_refused_when_solar_output_is_needed_and_unknown() -> None:
    kerala, maharashtra = load("kerala-lt1"), load("maharashtra-lt1b")
    home = Home("single_phase", 3000, 3000, "kerala-2020-net-metering")
    with pytest.raises(ValueError, match="solar plant made"):
        bill(reading(kerala, {}), home, kerala)
    big = Home("three_phase", 12_000, 5000, "maharashtra-2019-net-metering")
    with pytest.raises(ValueError, match="solar plant made"):
        bill(reading(maharashtra, {}), big, maharashtra)
    at_limit = replace(big, contract_w=10_000)
    lines = bill(reading(maharashtra, {}), at_limit, maharashtra).lines
    assert not [line for line in lines if line.kind == "grid_support"]
    with pytest.raises(ValueError, match="more than it takes in"):
        reading(kerala, {"08:00": 1}, {"08:00": 5}, generated=3)


def test_net_billing_banks_no_units() -> None:
    kerala = load("kerala-lt1")
    home = Home("single_phase", 3000, 3000, "kerala-2025-net-billing")
    with pytest.raises(ValueError, match="money, not units"):
        bill(reading(kerala, {}, generated=0), home, kerala, Bank(1000))


def test_gaps_are_listed_only_for_homes_they_touch() -> None:
    maharashtra, kerala = load("maharashtra-lt1b"), load("kerala-lt1")
    home = Home("three_phase", 12_000, 5000, "maharashtra-2019-net-metering")
    empty = reading(maharashtra, {}, generated=0)

    def about(home: Home, tariff: Tariff, readings: Readings) -> set[str]:
        return {gap.about for gap in bill(readings, home, tariff).missing}

    assert about(home, maharashtra, empty) == {"grid_support", "other"}
    assert about(replace(home, contract_w=10_000), maharashtra, empty) == {"other"}
    assert about(Home("three_phase", 12_000), maharashtra, empty) == {"other"}
    empty = reading(kerala, {}, generated=0)
    solar = Home("single_phase", 3000, 3000, "kerala-2020-net-metering")
    assert about(solar, kerala, empty) == {"year_end", "other"}
    assert about(replace(solar, scheme="kerala-2025-net-metering"), kerala, empty) == {"other"}


def test_every_open_reading_is_listed() -> None:
    def listed(tariff_id: str, home: Home) -> list[tuple[str | None, dict[str, str]]]:
        """Each scheme, with the choices that differ from the usual ones."""
        usual = asdict(Choices())
        return [
            (h.scheme, {k: v for k, v in asdict(c).items() if v != usual[k]})
            for h, c in ways(home, load(tariff_id), date(2026, 6, 1))
        ]

    cheap, taken = {"cancel_first": "cheap"}, {"march_charge": "taken"}
    plain = Home("single_phase", 5000, on_time_of_day=True)
    assert listed("bihar-ds2", plain) == [(None, {})]
    bihar = replace(plain, solar_w=3000, scheme="bihar-2018-same-zone")
    same, other = "bihar-2018-same-zone", "bihar-2018-any-hour"
    assert listed("bihar-ds2", bihar) == [(same, {}), (other, {}), (other, cheap)]

    new, old = "kerala-2025-net-metering", "kerala-2020-net-metering"
    kerala = Home("three_phase", 5000, 3000, new, on_time_of_day=True)
    assert listed("kerala-lt1", kerala) == [
        (new, {}),
        (new, taken),
        (new, cheap),
        (new, cheap | taken),
        (old, {}),
        (old, {"unknown_year_end": "nothing"}),
    ]
    billing = replace(kerala, scheme="kerala-2025-net-billing")
    assert listed("kerala-lt1", billing) == [(billing.scheme, {})]

    maharashtra = "maharashtra-2019-net-metering"
    big = Home("three_phase", 12_000, 3000, maharashtra)
    assert listed("maharashtra-lt1b", big) == [
        (maharashtra, {}),
        (maharashtra, {"grid_support": "not_yet"}),
        (maharashtra, {"grid_support": "not_yet", "kept_from": "after_netting"}),
    ]
    assert listed("maharashtra-lt1b", replace(big, earlier_solar=True)) == [
        (maharashtra, {}),
        (maharashtra, {"grid_support": "not_yet"}),
    ]


@pytest.mark.parametrize(
    ("home", "message"),
    [
        (Home("three_phase", 25_000, 5000, "kerala-2025-net-metering"), "a load of up to 20 kW"),
        (Home("single_phase", 10_000, 6000, "kerala-2025-net-metering"), "up to 5 kW"),
        (Home("single_phase", 3000, 4000, "kerala-2020-net-metering"), "larger than"),
    ],
)
def test_a_home_outside_one_of_the_disputed_rules_gets_no_answer(home: Home, message: str) -> None:
    kerala = load("kerala-lt1")
    assert bill(reading(kerala, {}, generated=0), home, kerala).total
    with pytest.raises(ValueError, match=f"under every set of rules.*{message}"):
        ways(home, kerala, date(2026, 6, 1))


def test_rules_that_have_not_started_are_not_a_reading() -> None:
    home = Home("single_phase", 3000, 4000, "kerala-2020-net-metering")
    found = ways(home, load("kerala-lt1"), date(2025, 6, 1))
    assert {h.scheme for h, _ in found} == {"kerala-2020-net-metering"}


def test_an_earlier_plant_may_stay_above_the_limit() -> None:
    kerala = load("kerala-lt1")
    home = Home("single_phase", 3000, 4000, "kerala-2025-net-metering")
    nothing = reading(kerala, {}, generated=0)
    with pytest.raises(ValueError, match="larger than"):
        bill(nothing, home, kerala)
    earlier = replace(home, earlier_solar=True)
    assert bill(nothing, earlier, kerala).total
    assert len(ways(earlier, kerala, date(2026, 6, 1))) == 4
    with pytest.raises(ValueError, match="larger than"):
        bill(nothing, replace(earlier, scheme="kerala-2025-net-billing"), kerala)


def test_bihar_refuses_homes_that_are_not_billed_by_time_of_day() -> None:
    bihar = load("bihar-ds2")
    home = Home("single_phase", 3000)
    with pytest.raises(ValueError, match="every home by time of day"):
        bill(reading(bihar, {}), home, bihar)
    with pytest.raises(ValueError, match="every home by time of day"):
        ways(home, bihar, date(2026, 6, 1))


def test_a_bill_says_which_reading_it_uses_and_what_was_kept() -> None:
    maharashtra = load("maharashtra-lt1b")
    home = Home("three_phase", 12_000, 12_000, "maharashtra-2019-net-metering")
    readings = reading(maharashtra, {}, {"09:00": 100}, generated=100)
    not_yet = Choices(grid_support="not_yet")
    result = bill(readings, home, maharashtra, choices=not_yet)
    assert result.choices == not_yet
    assert "grid support charge: not yet" in str(result.choices)
    [kept] = [line for line in result.lines if line.label.startswith("Units kept")]
    assert (kept.quantity, kept.paise, result.bank.wh) == (12_000, 0, 88_000)
    assert bill(readings, home, maharashtra).choices == Choices()


NONE_LEFT = Choices(unknown_year_end="nothing")


@pytest.mark.parametrize(
    ("scheme", "bank", "earlier", "choices", "expected"),
    [
        ("kerala-2025-net-metering", Bank(100_000), False, None, ("paid", -27_900)),
        ("kerala-2025-net-metering", Bank(100_000), True, None, ("paid", -30_800)),
        (
            "kerala-2020-net-metering",
            Bank(100_000),
            True,
            None,
            ("paid at the rate for 2024-25", -32_600),
        ),
        (
            "kerala-2020-net-metering",
            Bank(100_000),
            True,
            NONE_LEFT,
            ("rate not found, so not counted", 0),
        ),
        ("kerala-2025-net-billing", Bank(0, 12_345), False, None, ("paid", -12_345)),
        ("bihar-2018-same-zone", Bank(100_000), False, None, ("lapsed", 0)),
        ("bihar-2018-any-hour", Bank(100_000), False, None, ("lapsed", 0)),
        ("maharashtra-2019-net-metering", Bank(100_000), False, None, ("paid", -28_200)),
        ("bihar-2018-same-zone", Bank(), False, None, None),
    ],
)
def test_year_end(
    scheme: str,
    bank: Bank,
    earlier: bool,
    choices: Choices | None,
    expected: tuple[str, int] | None,
) -> None:
    tariff_id = next(i for i in tariff_ids() if i.startswith(scheme.split("-")[0]))
    home = Home("single_phase", 3000, 3000, scheme, earlier_solar=earlier)
    lines = settle(bank, home, load(tariff_id), choices)
    found = [(line.label.split(", ", 1)[1], line.paise) for line in lines]
    assert found == ([expected] if expected else [])


def test_a_year_can_cross_a_change_of_tariff() -> None:
    old = load("kerala-lt1")
    old = old.model_copy(update={"valid_to": date(2026, 3, 31)})
    new = old.model_copy(update={"valid_from": date(2026, 4, 1), "valid_to": date(2027, 3, 31)})
    home = Home("single_phase", 3000)
    months = [reading(old, {"06:00": 50}, month=date(2026, m, 1)) for m in (3, 4)]
    result = year(months, home, [new, old])
    assert result.total == 2 * 24_025
    with pytest.raises(ValueError, match="0 tariffs cover April 2026"):
        year(months, home, old)
    with pytest.raises(ValueError, match="2 tariffs cover March 2026"):
        year(months, home, [old, old, new])


def test_generation_is_read_for_every_step_or_none() -> None:
    kerala = load("kerala-lt1")
    month = [replace(step, generated=step.exported + 100) for step in steps(60)]
    readings = read_meter(month, kerala)
    assert readings.generated == sum(step.exported + 100 for step in month)
    assert readings.used == sum(readings.imported) + 100 * len(month)
    assert read_meter(steps(60), kerala).generated is None
    with pytest.raises(ValueError, match="every step, or for none"):
        read_meter([*month[:-1], replace(month[-1], generated=None)], kerala)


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


@pytest.mark.parametrize(
    ("scheme", "choices", "saved"),
    [
        ("bihar-2018-same-zone", Choices(), 48_972),
        ("bihar-2018-any-hour", Choices(), -4_897),
        ("bihar-2018-any-hour", Choices(cancel_first="cheap"), -1_484),
    ],
)
def test_the_two_readings_in_bihar_disagree_on_a_battery(
    scheme: str, choices: Choices, saved: int
) -> None:
    """A battery keeps 66 solar units and gives back 60 in the evening.

    Off-peak only: 60 x 8.162 = 489.72 saved. Any hour: the 6 lost units cost 48.97 if evening use
    is cancelled first. If other use is, 46 x 7.42 + 40 x 8.162 = 667.80 replaces 80 x 8.162.
    """
    tariff = load("bihar-ds2")
    home = Home("single_phase", 3000, 3000, scheme, on_time_of_day=True)
    without = reading(tariff, {"09:00": 20, "17:00": 100, "23:00": 60}, {"09:00": 100})
    with_battery = reading(tariff, {"09:00": 20, "17:00": 40, "23:00": 60}, {"09:00": 34})
    first = bill(without, home, tariff, choices=choices).total
    assert first - bill(with_battery, home, tariff, choices=choices).total == saved


@pytest.mark.parametrize(("tariff_id", "scheme"), SCHEMES)
def test_energy_lines_add_up_to_the_units_billed(tariff_id: str, scheme: str | None) -> None:
    tariff, rng = load(tariff_id), random.Random(5)
    for _ in range(100):
        home = random_home(tariff_id, scheme, rng)
        result = bill(random_reading(tariff, rng, solar=scheme is not None), home, tariff)
        energy = [
            line for line in result.lines if line.kind == "energy" and "change" not in line.label
        ]
        assert sum(line.quantity for line in energy) == result.billed_wh
        assert all(line.quantity == 1 for line in result.lines if line.unit == "month")
        assert result.bank.paise == 0 or (scheme is not None and "billing" in scheme)


def test_a_year_can_cross_december() -> None:
    kerala = load("kerala-lt1")
    months = [reading(kerala, {}, month=day) for day in (date(2025, 12, 1), date(2026, 1, 1))]
    assert len(year(months, Home("single_phase", 3000), kerala).bills) == 2


def test_a_tariff_must_cover_the_whole_month() -> None:
    kerala = load("kerala-lt1")
    for change in ({"valid_to": date(2026, 6, 15)}, {"valid_from": date(2026, 6, 15)}):
        part = kerala.model_copy(update=change)
        with pytest.raises(ValueError, match="does not cover June 2026"):
            bill(reading(part, {}), Home("single_phase", 3000), part)


@pytest.mark.parametrize(
    ("load_w", "extra"), [(10_000, []), (10_001, [21_500]), (20_000, [21_500]), (20_001, [43_000])]
)
def test_maharashtra_charges_each_started_block_above_10_kw(load_w: int, extra: list[int]) -> None:
    tariff = load("maharashtra-lt1b")
    lines = bill(reading(tariff, {}), Home("three_phase", load_w), tariff).lines
    assert [line.paise for line in lines if "above 10 kW" in line.label] == extra


def test_the_smallest_plant_is_allowed() -> None:
    bihar = load("bihar-ds2")
    home = Home("single_phase", 3000, 1000, "bihar-2018-same-zone", on_time_of_day=True)
    assert bill(reading(bihar, {}), home, bihar).total == 24_000
    with pytest.raises(ValueError, match="at least 1 kW"):
        bill(reading(bihar, {}), replace(home, solar_w=999), bihar)


@pytest.mark.parametrize(("contract", "plant"), [(0, 0), (-1, 0), (3000, -1)])
def test_sizes_must_be_positive(contract: int, plant: int) -> None:
    with pytest.raises(ValueError, match="must be positive"):
        Home("single_phase", contract, plant, "any" if plant else None)


def test_no_grid_support_line_without_units() -> None:
    kerala = load("kerala-lt1")
    home = Home("three_phase", 15_000, 12_000, "kerala-2025-net-metering")
    lines = bill(reading(kerala, {"08:00": 10}, generated=0), home, kerala).lines
    assert not [line for line in lines if line.kind == "grid_support"]


def test_one_watt_or_watt_hour_over_a_limit_counts() -> None:
    kerala, maharashtra = load("kerala-lt1"), load("maharashtra-lt1b")
    net, old = "kerala-2025-net-metering", "kerala-2020-net-metering"
    nothing = reading(kerala, {}, generated=0)
    for home in (
        Home("three_phase", 30_000, 20_001, net),
        Home("three_phase", 20_001, 5000, old),
        Home("single_phase", 10_000, 5001, old),
    ):
        with pytest.raises(ValueError, match="up to"):
            bill(nothing, home, kerala)

    def labels(units: float, home: Home, tariff: Tariff = kerala) -> list[str]:
        used = reading(tariff, {"18:00" if tariff is kerala else "17:00": units}, generated=100)
        return [line.label for line in bill(used, home, tariff).lines]

    plain = Home("three_phase", 5000, on_time_of_day=True)
    assert labels(250, plain)[-4] == "Units above 200"
    assert labels(250.001, plain)[0] == "Units, peak, 125% of the rate"
    assert labels(250.001, Home("single_phase", 5000))[0] == "Units, one rate for all"
    for size, charged in ((10_000, False), (10_001, True)):
        home = Home("three_phase", size, 5000, "maharashtra-2019-net-metering")
        found = "Grid support charge, units above 0" in labels(5, home, maharashtra)
        assert found == charged

    # Fixed charge: 50 units is the first row, and one watt-hour more is the second.
    fixed = [
        bill(reading(kerala, {"08:00": u}), Home("single_phase", 5000), kerala)
        for u in (50, 50.001)
    ]
    assert [b.lines[-3].paise for b in fixed] == [5000, 8500]


def test_scaling_starts_above_2_kw() -> None:
    kerala = load("kerala-lt1")
    out = reading(kerala, {}, {"18:00": 500}, generated=500)
    banks = [
        bill(out, Home("single_phase", 5000, size, "kerala-2025-net-metering"), kerala).bank.wh
        for size in (2000, 2001)
    ]
    assert banks[1] > banks[0] * 1.3


def test_readings_need_an_amount_for_each_part() -> None:
    good = reading(load("bihar-ds2"), {})
    for change in ({"imported": (0,)}, {"exported": (0,)}):
        with pytest.raises(ValueError, match="each part of the day"):
            replace(good, **change)  # type: ignore[arg-type]


@pytest.mark.parametrize(("peak_w", "kw"), [(3000, 3), (3001, 4), (4000, 4), (4001, 5)])
def test_bihar_bills_each_started_kw_of_demand(peak_w: int, kw: int) -> None:
    tariff = load("bihar-ds2")
    result = bill(
        reading(tariff, {}, peak_w=peak_w), Home("single_phase", 4000, on_time_of_day=True), tariff
    )
    assert result.total == kw * 8000


def test_solar_output_can_be_zero_but_not_negative() -> None:
    kerala = load("kerala-lt1")
    dark = [replace(step, exported=0, generated=0) for step in steps(60)]
    assert read_meter(dark, kerala).generated == 0
    with pytest.raises(ValueError, match="every step, or for none"):
        read_meter([replace(dark[0], generated=-1), *dark[1:]], kerala)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"minutes": 0}, "bad step"),
        ({"imported": -1}, "bad step"),
        ({"exported": -1}, "bad step"),
        ({"minutes": 120}, "runs past midnight"),
    ],
)
def test_bad_steps_are_refused(change: dict[str, int], message: str) -> None:
    month = steps(60)
    late = [*month[:23], replace(month[23], **change), *month[24:]]
    with pytest.raises(ValueError, match=message):
        read_meter(late, load("kerala-lt1"))


def test_grid_support_lines_say_where_each_rate_starts() -> None:
    kerala = load("kerala-lt1")
    home = Home("three_phase", 15_000, 12_000, "kerala-2025-net-metering")
    used = reading(kerala, {"18:00": 500}, {"08:00": 900}, generated=1000)
    lines = [li for li in bill(used, home, kerala).lines if li.kind == "grid_support"]
    assert [(li.label, li.quantity) for li in lines] == [
        ("Grid support charge, units above 0", 300_000),
        ("Grid support charge, units above 300", 200_000),
    ]


def test_a_gap_counts_only_for_the_homes_that_its_text_is_about() -> None:
    """Kerala's two-month bills are for homes without solar. Homes with solar are billed monthly."""
    kerala = load("kerala-lt1")
    item = "How slabs apply to a two-month bill"
    plain = bill(reading(kerala, {}), Home("single_phase", 3000), kerala)
    assert item in [gap.item for gap in plain.missing]
    for scheme in kerala.solar:
        home = Home("single_phase", 3000, 3000, scheme.id)
        found = bill(reading(kerala, {}, generated=0), home, kerala)
        assert item not in [gap.item for gap in found.missing]


@pytest.mark.parametrize("tariff_id", tariff_ids())
def test_every_gap_that_could_change_an_answer_has_plain_words(tariff_id: str) -> None:
    for item in load(tariff_id).missing:
        assert bool(item.plain) == item.could_change_answer


def test_a_gap_above_a_load_is_not_listed_for_a_smaller_home() -> None:
    tariff = load("maharashtra-lt1b")
    item = "Whether the grid support charge is being billed yet"
    for contract_w, listed in ((10_000, False), (10_001, True)):
        home = Home("three_phase", contract_w, 3000, "maharashtra-2019-net-metering")
        found = bill(reading(tariff, {}, generated=0), home, tariff)
        assert (item in [g.item for g in found.missing]) == listed


@pytest.mark.parametrize("tariff_id", tariff_ids())
def test_the_fuel_surcharge_is_a_small_missing_item_everywhere(tariff_id: str) -> None:
    fuel = [g for g in load(tariff_id).missing if g.plain == "the fuel surcharge"]
    assert [(g.could_change_answer, g.margin) for g in fuel] == [(True, "1.25")]
