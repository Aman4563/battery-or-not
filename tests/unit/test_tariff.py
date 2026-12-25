import json
import re
from collections.abc import Callable
from datetime import date
from importlib.resources import files
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError
from typer.testing import CliRunner

from batteryornot import tariff as t
from batteryornot.cli import app

IDS = ("bihar-ds2", "kerala-lt1", "maharashtra-lt1b")

# Typed a second time from the text of the documents, not copied from the tariff files.
# Units: (last unit, paise). Zones: (first minute, last minute, value).
UNITS = {
    "kerala-lt1": (
        [(50, 335), (100, 425), (150, 535), (200, 720), (250, 850)],
        [(300, 675), (350, 760), (400, 795), (500, 825), (None, 920)],
    ),
    "bihar-ds2": ([(None, 742)], []),
    "maharashtra-lt1b": ([(100, 396), (300, 1080), (500, 1503), (None, 1753)], []),
}
HOURS = {
    "kerala-lt1": [(0, 6, 100), (6, 18, 90), (18, 22, 125), (22, 24, 100)],
    "bihar-ds2": [(0, 9, 100), (9, 17, 80), (17, 23, 110), (23, 24, 100)],
    "maharashtra-lt1b": [(0, 9, 0), (9, 17, -8500), (17, 24, 0)],
}
KERALA_FIXED = """
50 50 130 | 100 85 175 | 150 105 205 | 200 140 215 | 250 160 235
300 220 240 | 350 240 250 | 400 260 260 | 500 285 285 | None 310 310
"""


def raw(tariff_id: str = "kerala-lt1") -> dict[str, Any]:
    text = (files("batteryornot") / "tariffs" / f"{tariff_id}.json").read_text("utf-8")
    data: dict[str, Any] = json.loads(text)
    return data


def test_every_file_loads() -> None:
    assert t.tariff_ids() == IDS
    for tariff_id in IDS:
        assert t.load(tariff_id).id == tariff_id


def test_the_tariff_page_names_every_tariff() -> None:
    page = (Path(__file__).resolve().parents[2] / "docs" / "TARIFFS.md").read_text("utf-8")
    assert all(f"`{tariff_id}`" in page for tariff_id in IDS)


def test_the_answer_page_gives_the_highest_surcharges_of_the_files() -> None:
    page = (Path(__file__).resolve().parents[2] / "docs" / "answer.md").read_text("utf-8")
    for tariff_id in IDS:
        tariff = t.load(tariff_id)
        (most,) = (gap.highest for gap in tariff.missing if gap.highest)
        duty = "None added, as we found no text on it" if most.duty is None else "None"
        if most.duty:
            assert tariff.duty
            duty = f"{tariff.duty.percent}%"
        rupees = f"Rs {most.rate / 10_000:.2f} a unit"
        assert f"| {tariff.state} | {rupees} | {most.when} | {duty} |" in page


def test_every_source_is_used() -> None:
    used = {cite.source for i in IDS for _, _, cite in t.cited(t.load(i))}
    assert used == set(t.sources())


@pytest.mark.parametrize("tariff_id", IDS)
def test_unit_prices_match_a_second_reading(tariff_id: str) -> None:
    units = t.load(tariff_id).units
    each, whole = UNITS[tariff_id]
    assert [(s.up_to, s.rate) for s in units.each_slab] == [(n, p * 100) for n, p in each]
    assert [(s.up_to, s.rate) for s in units.whole_period] == [(n, p * 100) for n, p in whole]


@pytest.mark.parametrize("tariff_id", IDS)
def test_time_of_day_matches_a_second_reading(tariff_id: str) -> None:
    tariff = t.load(tariff_id)
    assert tariff.time_of_day is not None
    values = tariff.time_of_day.percent or tariff.time_of_day.per_unit
    periods = [(p.start, p.end, values[z.id]) for z in tariff.zones for p in z.periods]
    assert sorted(periods) == [(a * 60, b * 60, v) for a, b, v in HOURS[tariff_id]]


def test_fixed_charges_match_a_second_reading() -> None:
    kerala, bihar, maharashtra = (
        t.load(i).fixed for i in ("kerala-lt1", "bihar-ds2", "maharashtra-lt1b")
    )
    assert isinstance(kerala, t.FixedByUnits)
    rows = [f"{r.up_to} {r.single_phase / 10**4:g} {r.three_phase / 10**4:g}" for r in kerala.rows]
    assert rows == [" ".join(row.split()) for row in re.split(r"[|\n]", KERALA_FIXED.strip())]
    assert isinstance(bihar, t.FixedByDemand)
    assert (bihar.per_kw, bihar.least_percent_of_contract) == (800_000, 75)
    # The sentence on a contract that fits speaks of "the double charge".
    assert (bihar.excess_above_percent_of_contract, bihar.excess_multiplier) == (105, 2)
    assert bihar.max_kw_single_phase == 7
    assert isinstance(maharashtra, t.FixedByPhase)
    assert (maharashtra.single_phase, maharashtra.three_phase) == (1_300_000, 4_350_000)
    assert (maharashtra.per_10_kw_above_10_kw, maharashtra.urban) == (2_150_000, 100_000)


def test_other_charges_match_a_second_reading() -> None:
    duties = {i: t.load(i).duty for i in IDS}
    assert {i: d and (d.percent, d.on) for i, d in duties.items()} == {
        "kerala-lt1": (10, "energy"),
        "bihar-ds2": None,
        "maharashtra-lt1b": (16, "energy_and_fixed"),
    }
    assert [(m.single_phase, m.three_phase, m.only) for m in t.load("kerala-lt1").meter_rent] == [
        (60_000, 150_000, "everyone"),
        (100_000, 200_000, "solar"),
        (300_000, 350_000, "solar"),
    ]
    assert [(p.rate, p.only) for p in t.load("bihar-ds2").per_unit] == [(-2500, "prepaid")]
    assert [(p.rate, p.only) for p in t.load("maharashtra-lt1b").per_unit] == [(16_000, "everyone")]


def test_maharashtra_totals_agree_with_the_order() -> None:
    """The order also prints energy plus wheeling. One of its four totals is a paisa higher."""
    tariff = t.load("maharashtra-lt1b")
    totals = [s.rate + tariff.per_unit[0].rate for s in tariff.units.each_slab]
    printed = (55_600, 124_000, 166_400, 191_300)
    assert [p - x for p, x in zip(printed, totals, strict=True)] == [0, 0, 100, 0]


def test_kerala_solar_homes_pay_the_fixed_charge_for_all_the_units_they_use() -> None:
    fixed = t.load("kerala-lt1").fixed
    assert isinstance(fixed, t.FixedByUnits) and fixed.solar is not None
    assert (fixed.solar.units, fixed.solar.or_per_kw) == ("all_units_used", 470_000)


def netting(scheme: t.NetMetering | t.NetBilling) -> t.NetMetering:
    assert isinstance(scheme, t.NetMetering)
    return scheme


def test_kerala_2025_net_metering_matches_a_second_reading() -> None:
    scheme = netting(t.load("kerala-lt1").solar[0])
    rule = scheme.netting
    assert isinstance(rule, t.Scaled)
    assert rule.into_bank == {"solar": 100, "peak": 133, "off_peak": 117}
    assert rule.out_of_bank == {"solar": 100, "peak": 75, "off_peak": 85}
    assert rule.use_order == ("solar", "off_peak", "peak")
    assert (rule.unscaled_up_to_kw, rule.monthly_charge_percent) == (2, 2)
    assert rule.surplus_pays_charges is True
    assert sorted((p.start, p.end, z.id) for z in rule.zones for p in z.periods) == [
        (0, 480, "off_peak"),
        (480, 1080, "solar"),
        (1080, 1410, "peak"),
        (1410, 1440, "off_peak"),
    ]
    end = scheme.year_end
    assert (end.rate, end.rate_for_earlier_homes) == (27_900, 30_800)
    support = scheme.grid_support
    assert support is not None and support.condition is None
    assert support.units == "banked_units_used_outside_solar_hours"
    assert [(slab.up_to, slab.rate) for slab in support.rates] == [(300, 5000), (None, 10_000)]
    assert (support.above_kw, support.size_of) == (10, "plant")


def test_kerala_net_billing_matches_a_second_reading() -> None:
    billing = t.load("kerala-lt1").solar[1]
    assert isinstance(billing, t.NetBilling) and billing.peak is not None
    assert billing.export_rate == 30_700
    assert (billing.peak.start, billing.peak.end, billing.peak.percent) == (1080, 1410, 150)


def test_other_solar_schemes_match_a_second_reading() -> None:
    old = netting(t.load("kerala-lt1").solar[2])
    same, other = map(netting, t.load("bihar-ds2").solar)
    maharashtra = netting(t.load("maharashtra-lt1b").solar[0])
    assert old.netting == other.netting == maharashtra.netting == t.AnyHour(kind="any_hour")
    assert same.netting == t.SameZone(kind="same_zone", rest_counts_as="off_peak")
    ends = [scheme.year_end for scheme in (old, same, other, maharashtra)]
    assert [(end.kind, end.rate) for end in ends] == [
        ("unknown", None),
        ("lapses", None),
        ("lapses", None),
        ("paid", 28_200),
    ]
    assert old.year_end.last is not None
    assert (old.year_end.last.rate, old.year_end.last.year) == (32_600, "2024-25")
    support = maharashtra.grid_support
    assert support is not None and support.condition is not None and "5,000 MW" in support.condition
    assert (support.units, support.above_kw, support.size_of) == ("all_units_made", 10, "load")
    assert [(slab.up_to, slab.rate) for slab in support.rates] == [(None, 19_600)]
    before = support.until_then
    assert before is not None
    assert (before.percent_of_exports, str(before.plants_from)) == (12, "2020-03-30")


def test_who_pays_by_time_of_day_matches_a_second_reading() -> None:
    found = {}
    for tariff_id in IDS:
        change = t.load(tariff_id).time_of_day
        assert change is not None
        found[tariff_id] = (change.phases, change.above_units)
    assert found == {
        "kerala-lt1": ("three_phase", 250),
        "bihar-ds2": ("any", None),
        "maharashtra-lt1b": ("any", None),
    }
    billed = {
        s.id: netting(s).time_of_day
        for i in IDS
        for s in t.load(i).solar
        if s.kind != "net_billing"
    }
    assert billed == {
        "kerala-2025-net-metering": True,
        "kerala-2020-net-metering": False,
        "bihar-2018-same-zone": True,
        "bihar-2018-any-hour": True,
        "maharashtra-2019-net-metering": True,
    }


def test_limits_match_a_second_reading() -> None:
    """Start; smallest plant; largest plant; largest on one phase; within the load; largest load."""
    found = {
        s.id: (
            str(s.limits.starts),
            s.limits.min_kw,
            s.limits.max_kw,
            s.limits.max_kw_single_phase,
            s.limits.within_load,
            s.limits.max_load_kw,
        )
        for i in IDS
        for s in t.load(i).solar
    }
    assert found == {
        "kerala-2025-net-metering": ("2026-01-01", 1, 20, None, True, None),
        "kerala-2025-net-billing": ("2026-01-01", 1, 1000, None, True, None),
        "kerala-2020-net-metering": ("2020-06-05", 1, 20, 5, False, 20),
        "bihar-2018-same-zone": ("2018-04-03", 1, None, None, True, None),
        "bihar-2018-any-hour": ("2018-04-03", 1, None, None, True, None),
        "maharashtra-2019-net-metering": ("2019-12-30", 1, None, None, True, None),
    }


def test_only_kerala_2025_net_metering_keeps_earlier_plants_of_any_size() -> None:
    kept = [s.id for i in IDS for s in t.load(i).solar if s.limits.earlier_plants_stay]
    assert kept == ["kerala-2025-net-metering"]


def test_only_bihar_bills_every_home_by_time_of_day() -> None:
    changes = {i: t.load(i).time_of_day for i in IDS}
    assert [i for i, change in changes.items() if change and change.required] == ["bihar-ds2"]


def test_missing_items() -> None:
    found = {
        (i, gap.about, gap.could_change_answer, gap.above_load_kw)
        for i in IDS
        for gap in t.load(i).missing
    }
    assert found == {
        ("bihar-ds2", "subsidy", True, None),
        ("bihar-ds2", "duty", True, None),
        ("bihar-ds2", "other", True, None),
        ("bihar-ds2", "other", False, None),
        ("kerala-lt1", "other", True, None),
        ("kerala-lt1", "year_end", True, None),
        ("maharashtra-lt1b", "grid_support", True, 10),
        ("maharashtra-lt1b", "other", True, None),
    }
    assert [len(t.load(i).missing) for i in IDS] == [5, 3, 2]


def test_the_highest_surcharges_match_a_second_reading() -> None:
    """Rupees for each unit, the electricity duty on that, and when homes paid it."""
    found = {
        i: [
            (gap.plain, t.rupees(most.rate), most.duty, most.when)
            for gap in t.load(i).missing
            if (most := gap.highest)
        ]
        for i in IDS
    }
    assert found == {
        "bihar-ds2": [("the fuel surcharge", "1.18", None, "June 2011")],
        "kerala-lt1": [
            (
                "the fuel surcharge",
                "0.50",
                0,
                "20 August 2008 to 28 February 2009, above 80 units a month",
            )
        ],
        # 16% of Rs 2.35 is 37.6 paise.
        "maharashtra-lt1b": [
            (
                "the fuel surcharge",
                "2.35",
                3760,
                "July to November 2022, above 500 units a month",
            )
        ],
    }


def test_a_surcharge_costs_its_rate_and_the_duty_that_is_known() -> None:
    each = {i: g.highest.with_duty for i in IDS for g in t.load(i).missing if g.highest}
    assert each == {"bihar-ds2": 11_800, "kerala-lt1": 5000, "maharashtra-lt1b": 27_260}


# Typed again from the documents: what each part of a file rests on, as source and page.
PAGES = {
    "bihar-ds2: units": "berc-order-2026 67",
    "bihar-ds2: time_of_day": "berc-order-2026 77, berc-order-2026 56",
    "bihar-ds2: per_unit[0]": "berc-order-2026 75",
    "bihar-ds2: fixed": "berc-order-2026 67, berc-order-2026 74, berc-order-2026 64",
    "bihar-ds2: solar[0]": "berc-solar-2018 6",
    "bihar-ds2: solar[0].limits": "berc-solar-2018 4",
    "bihar-ds2: solar[0].year_end": "berc-solar-2018 6",
    "bihar-ds2: missing[2].highest": "berc-fuel-2011 6",
    "kerala-lt1: units": "kserc-schedule-2024 5",
    "kerala-lt1: time_of_day": "kserc-schedule-2024 40, kserc-schedule-2024 4",
    "kerala-lt1: fixed": "kserc-schedule-2024 5",
    "kerala-lt1: fixed.solar": "kserc-fixed-2025 48, kserc-fixed-2025 42",
    "kerala-lt1: meter_rent[0]": "kserc-order-2024 112",
    "kerala-lt1: meter_rent[1]": "kserc-order-2024 112",
    "kerala-lt1: meter_rent[2]": "kserc-order-2024 112",
    "kerala-lt1: duty": "kseb-duty None",
    "kerala-lt1: solar[0]": "kserc-solar-2025 39, kserc-solar-2025 40, kserc-solar-2025 18, "
    "kserc-solar-2025 15, kserc-solar-2025 41",
    "kerala-lt1: solar[0].limits": "kserc-solar-2025 18, kserc-solar-2025 19, "
    "kserc-solar-2025 18, kserc-solar-2025 2",
    "kerala-lt1: solar[0].year_end": "kserc-solar-2025 41",
    "kerala-lt1: solar[0].grid_support": "kserc-solar-2025 42, kserc-solar-2025 41",
    "kerala-lt1: solar[1]": "kserc-solar-2025 43, kserc-solar-2025 19",
    "kerala-lt1: solar[1].limits": "kserc-solar-2025 19, kserc-solar-2025 2",
    "kerala-lt1: solar[1].peak": "kserc-solar-2025 43, kserc-solar-2025 15",
    "kerala-lt1: solar[2]": "kserc-solar-2020 31, kserc-solar-2020 32, kserc-order-2024 119",
    "kerala-lt1: solar[2].limits": "kserc-solar-2020 22, kserc-solar-2020 23, "
    "kserc-solar-2020 31, kserc-solar-2020 1",
    "kerala-lt1: solar[2].year_end": "kserc-solar-2020 33",
    "kerala-lt1: solar[2].year_end.last": "kserc-year-end-2026 32",
    "kerala-lt1: missing[1].highest": "kseb-fuel-2008 1, kseb-fuel-2008 2, kseb-fuel-2009 1",
    "maharashtra-lt1b: units": "merc-order-2026 95, merc-order-2025 583",
    "maharashtra-lt1b: time_of_day": "merc-order-2026 77, merc-order-2025 568",
    "maharashtra-lt1b: per_unit[0]": "merc-order-2026 95",
    "maharashtra-lt1b: fixed": "merc-order-2026 95, merc-order-2025 729, merc-order-2026 90",
    "maharashtra-lt1b: duty": "msedcl-duty-2016 1, maharashtra-duty-act 3",
    "maharashtra-lt1b: solar[0]": "merc-solar-2019 12, merc-order-2025 571, merc-order-2025 570",
    "maharashtra-lt1b: solar[0].limits": "merc-solar-2019 6, merc-solar-2019 1",
    "maharashtra-lt1b: solar[0].year_end": "merc-year-end-2026 7, merc-year-end-2026 11, "
    "merc-solar-2019 12",
    "maharashtra-lt1b: solar[0].grid_support": "merc-order-2026 84, merc-order-2026 83",
    "maharashtra-lt1b: solar[0].grid_support.until_then": "merc-order-2025 581, merc-order-2026 84",
    "maharashtra-lt1b: missing[1].highest": "merc-fuel-2022 24, maharashtra-duty-act 3",
}


def test_page_numbers_match_a_second_list() -> None:
    found: dict[str, list[str]] = {}
    for tariff_id in IDS:
        for path, holder, cite in t.cited(t.load(tariff_id)):
            if not isinstance(holder, t.DISPUTE_ONLY):
                found.setdefault(f"{tariff_id}: {path}", []).append(f"{cite.source} {cite.page}")
    pages = {path: ", ".join(cites) for path, cites in found.items()}
    for part in ("", ".limits", ".year_end"):
        assert pages.pop(f"bihar-ds2: solar[1]{part}") == PAGES[f"bihar-ds2: solar[0]{part}"]
    assert pages == PAGES


def pages(cites: tuple[t.Cite, ...]) -> list[str]:
    return [f"{cite.source} {cite.page}" for cite in cites]


def test_pages_behind_disputes_and_gaps_match_a_second_list() -> None:
    for scheme in t.load("kerala-lt1").solar:
        assert [pages(p.cite) for p in scheme.status.positions] == [
            ["kserc-solar-2025 2", "luminity-kerala None"],
            ["kerala-assembly-2026 1", "kerala-stay-2025 4"],
        ]
    assert [pages(p.cite) for p in t.load("bihar-ds2").solar[0].status.positions] == [
        ["berc-solar-2018 6", "merc-order-2025 570"],
        ["berc-solar-2018 6"],
    ]
    assert {i: [pages(gap.cite) for gap in t.load(i).missing] for i in IDS} == {
        "bihar-ds2": [
            ["bihar-subsidy-faq 2"],
            ["bihar-subsidy-faq 1"],
            ["berc-order-2026 74"],
            ["berc-order-2026 74", "berc-order-2026 75"],
            ["berc-order-2026 74"],
        ],
        "kerala-lt1": [
            ["kserc-schedule-2024 40", "kserc-fixed-2025 43"],
            [],
            ["kserc-year-end-2026 32", "kerala-assembly-2026 1"],
        ],
        "maharashtra-lt1b": [["merc-order-2026 84"], []],
    }


def test_document_lengths() -> None:
    """Counted by a PDF reader, so that a page that doesn't exist is refused."""
    assert {s.id: s.pages for s in t.sources().values() if s.pages} == {
        "kserc-schedule-2024": 42,
        "kserc-order-2024": 291,
        "kserc-solar-2025": 102,
        "kserc-solar-2020": 76,
        "kserc-fixed-2025": 48,
        "kserc-year-end-2026": 33,
        "kerala-assembly-2026": 2,
        "kerala-stay-2025": 5,
        "berc-order-2026": 117,
        "berc-solar-2018": 8,
        "bihar-subsidy-faq": 5,
        "merc-order-2026": 123,
        "merc-order-2025": 827,
        "merc-solar-2019": 32,
        "msedcl-duty-2016": 6,
        "maharashtra-duty-act": 20,
        "merc-year-end-2026": 13,
        "kseb-fuel-2008": 5,
        "kseb-fuel-2009": 3,
        "berc-fuel-2011": 7,
        "merc-fuel-2022": 26,
    }


def test_the_kerala_dispute_states_both_sides_with_dates() -> None:
    for scheme in t.load("kerala-lt1").solar:
        assert scheme.status.state == "disputed"
        assert [str(p.as_of) for p in scheme.status.positions] == ["2025-11-05", "2026-10-27"]
        assert "not settled" in scheme.status.positions[1].says


def test_bihar_holds_both_readings_of_its_solar_rule() -> None:
    schemes = t.load("bihar-ds2").solar
    assert [s.status.state for s in schemes] == ["unclear", "unclear"]
    assert schemes[0].status == schemes[1].status


def test_dates() -> None:
    assert {i: (str(t.load(i).valid_from), str(t.load(i).valid_to)) for i in IDS} == {
        "bihar-ds2": ("2026-04-01", "2027-03-31"),
        "kerala-lt1": ("2025-04-01", "2027-03-31"),
        "maharashtra-lt1b": ("2026-04-01", "2027-03-31"),
    }
    bihar = t.load("bihar-ds2")
    assert bihar.applies_on(date(2026, 4, 1)) and not bihar.applies_on(date(2026, 3, 31))
    assert bihar.applies_on(date(2027, 3, 31)) and not bihar.applies_on(date(2027, 4, 1))
    dated = {source.id: str(source.dated) for source in t.sources().values()}
    assert dated == {
        "kserc-schedule-2024": "2024-12-09",
        "kserc-order-2024": "2024-12-05",
        "kserc-solar-2025": "2025-11-05",
        "kserc-solar-2020": "2020-06-05",
        "kserc-fixed-2025": "2025-09-22",
        "kserc-year-end-2026": "2026-07-27",
        "kerala-assembly-2026": "2026-10-27",
        "kerala-stay-2025": "2025-11-10",
        "kseb-duty": "None",
        "luminity-kerala": "2026-10-22",
        "berc-order-2026": "2026-03-18",
        "berc-solar-2018": "2018-04-03",
        "bihar-subsidy-faq": "None",
        "merc-order-2026": "2026-03-25",
        "merc-order-2025": "2025-03-28",
        "merc-solar-2019": "2019-12-30",
        "msedcl-duty-2016": "2016-11-10",
        "maharashtra-duty-act": "None",
        "merc-year-end-2026": "2026-03-30",
        "kseb-fuel-2008": "2008-08-19",
        "kseb-fuel-2009": "2009-03-02",
        "berc-fuel-2011": "2011-09-03",
        "merc-fuel-2022": "2022-07-01",
    }
    for source in t.sources().values():
        read = "2026-12-25" if "-fuel-" in source.id else "2026-12-23"
        assert str(source.read_on) == read, source.id


Change = Callable[[dict[str, Any]], object]

BAD: list[tuple[Change, str]] = [
    (lambda d: d.update(colour="red"), "Extra inputs"),
    (lambda d: d["units"]["each_slab"][0].update(rate=3.35), "a rate is a string"),
    (lambda d: d["units"]["each_slab"][0].update(rate="3.35001"), "a rate is a string"),
    (lambda d: d["units"].update(cite=[]), "at least 1 item"),
    (lambda d: d["units"]["cite"][0].update(source="nowhere"), "unknown source"),
    (lambda d: d["units"]["cite"][0].update(page=None), "no page given"),
    (
        lambda d: d["units"].update(
            cite=[{"source": "luminity-kerala", "page": None, "where": "Guide"}]
        ),
        "a report can't support",
    ),
    (
        lambda d: d["units"].update(
            cite=[{"source": "kerala-stay-2025", "page": 1, "where": "Copy"}]
        ),
        "no official source",
    ),
    (lambda d: d["units"]["each_slab"].reverse(), "out of order"),
    (lambda d: d["units"]["whole_period"].pop(), "only the last slab"),
    (lambda d: d["zones"][0]["periods"][0].update(end="17:59"), "gap or overlap"),
    (lambda d: d["zones"][0]["periods"][0].update(end="18:01"), "gap or overlap"),
    (lambda d: d["zones"][2]["periods"].pop(0), "end of the day"),
    (lambda d: d["zones"][1].update(id="normal"), "same id"),
    (lambda d: d["time_of_day"]["percent"].pop("peak"), "don't match the zones"),
    (lambda d: d["time_of_day"].update(kind="per_unit"), "matches the kind"),
    (lambda d: d["solar"][0]["status"]["positions"].pop(), "two different positions"),
    (lambda d: d["solar"][0]["netting"]["out_of_bank"].pop("peak"), "every zone needs"),
    (lambda d: d["solar"][0]["year_end"].pop("rate"), "year-end rate"),
    (lambda d: d.update(valid_to="2020-01-01"), "ends before it starts"),
    (lambda d: d.update(duty=None), "duty must list it as missing"),
    (lambda d: d["units"]["each_slab"][0].update(rate="335"), "less than or equal"),
    (lambda d: d["units"]["each_slab"][0].update(rate="-3.35"), "greater than or equal"),
    (lambda d: d["units"]["each_slab"][0].update(up_to=-5), "out of order"),
    (lambda d: d["units"]["each_slab"][0].update(up_to=0), "out of order"),
    (lambda d: d["units"]["each_slab"][1].update(up_to=50), "out of order"),
    (lambda d: d["units"].update(each_slab=[]), "no slabs"),
    (lambda d: d["fixed"]["rows"].reverse(), "only the last slab"),
    (lambda d: d["fixed"]["rows"].pop(), "only the last slab"),
    (lambda d: d["fixed"]["rows"][1].update(up_to=40), "out of order"),
    (lambda d: d["fixed"]["rows"][0].update(single_phase="5000"), "less than or equal"),
    (lambda d: d["fixed"]["solar"].update(or_per_kw="-47"), "greater than or equal"),
    (lambda d: d["meter_rent"][0].update(single_phase="600"), "less than or equal"),
    (lambda d: d["time_of_day"]["percent"].update(peak=9000), "less than or equal"),
    (lambda d: d["solar"][0]["netting"]["into_bank"].update(peak=9000), "less than or equal"),
    (lambda d: d["solar"][0]["netting"]["use_order"].append("solar"), "every zone needs"),
    (
        lambda d: d["solar"][0]["netting"]["zones"][0]["periods"][0].update(end="17:30"),
        "gap or overlap",
    ),
    (lambda d: d["solar"][0]["limits"].update(min_kw=30), "above the smallest"),
    (lambda d: d["solar"][0]["limits"].update(min_kw=-1), "above the smallest"),
    (lambda d: d["solar"][0]["grid_support"]["rates"].reverse(), "only the last slab"),
    (lambda d: d["solar"][0]["status"].update(state="in_force"), "no opposing positions"),
    (lambda d: d["solar"][1].update(id=d["solar"][0]["id"]), "two solar schemes"),
    (lambda d: d["solar"][0]["year_end"].update(kind="lapses", rate=None), "needs a payment"),
    (lambda d: d["solar"][2]["year_end"].update(kind="lapses"), "was not found"),
    (lambda d: d["missing"].pop(), "year-end rate must be listed"),
    (lambda d: d["units"]["cite"][0].update(page=9999), "has no page 9999"),
    (lambda d: d["missing"][1]["highest"].update(rate="0"), "greater than 0"),
    (lambda d: d["missing"][1]["highest"].update(rate="118"), "less than or equal"),
    (lambda d: d["missing"][1]["highest"].update(duty="0.04"), "the tariff's own percentage"),
    (lambda d: d["missing"][1]["highest"].update(duty=None), "known if the tariff's duty is"),
    (lambda d: d["missing"][1]["highest"].update(cite=[]), "at least 1 item"),
    (
        lambda d: d["missing"][1]["highest"].update(
            cite=[{"source": "luminity-kerala", "page": None, "where": "Guide"}]
        ),
        "a report can't support",
    ),
    (lambda d: d["missing"][0].update(highest=d["missing"][1]["highest"]), "only one item"),
]


@pytest.mark.parametrize(("change", "message"), BAD, ids=[f"{i}" for i in range(len(BAD))])
def test_bad_files_are_refused(change: Change, message: str) -> None:
    data = raw()
    change(data)
    with pytest.raises((ValidationError, ValueError), match=message):
        t.parse(json.dumps(data), t.sources())


def test_a_charge_for_everyone_is_not_negative() -> None:
    data = raw("maharashtra-lt1b")
    data["per_unit"][0]["rate"] = "-1.60"
    with pytest.raises(ValidationError, match="can't be negative"):
        t.parse(json.dumps(data), t.sources())


def test_a_charge_that_already_applies_has_nothing_before_it() -> None:
    data = raw("maharashtra-lt1b")
    data["solar"][0]["grid_support"]["condition"] = None
    with pytest.raises(ValidationError, match="nothing before it"):
        t.parse(json.dumps(data), t.sources())


def test_left_over_units_need_a_real_zone() -> None:
    data = raw("bihar-ds2")
    data["solar"][0]["netting"]["rest_counts_as"] = "night"
    with pytest.raises(ValidationError, match="zone that doesn't exist"):
        t.parse(json.dumps(data), t.sources())


@pytest.mark.parametrize(
    "change", [{"url": "http://example.org"}, {"pages": None}, {"sha256": None}, {"pages": 0}]
)
def test_bad_sources_are_refused(change: dict[str, Any]) -> None:
    source = t.sources()["kserc-schedule-2024"].model_dump(mode="json")
    t.Source.model_validate(source)
    with pytest.raises(ValidationError):
        t.Source.model_validate(source | change)


def test_the_unchanged_file_is_accepted() -> None:
    t.parse(json.dumps(raw()), t.sources())


@pytest.mark.parametrize(
    ("text", "rate"), [("6.075", 60_750), ("-0.85", -8500), ("0", 0), ("310", 3_100_000)]
)
def test_rates_are_exact_and_print_back(text: str, rate: int) -> None:
    assert t.parse_rate(text) == rate
    assert t.parse_rate(t.rupees(rate)) == rate


def test_unknown_tariff() -> None:
    with pytest.raises(KeyError, match="known: bihar-ds2"):
        t.load("../sources")


def test_the_command_shows_disputes_and_gaps() -> None:
    result = CliRunner().invoke(app, ["tariffs"])
    assert result.exit_code == 0
    assert "Net billing under the 2025 regulations (disputed)" in result.output
    assert "not included, could change the answer: State subsidy in 2026-27" in result.output


def test_kerala_schemes_say_what_the_sentence_stands_on_and_leaves_out() -> None:
    said = {s.id: (s.plain, s.left_out) for i in IDS for s in t.load(i).solar}
    note = (
        "Not worked out: selling all your solar power to the grid, which the disputed 2025 rules "
        "allow, with a higher price for battery power at peak."
    )
    assert {i: found for i, found in said.items() if found != (None, None)} == {
        "kerala-2020-net-metering": ("Kerala's 2020 rules", note),
        "kerala-2025-net-metering": ("Kerala's 2025 rules", note),
        "kerala-2025-net-billing": ("Kerala's 2025 rules", note),
    }
