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
    rows = [f"{r.up_to} {r.single_phase // 10**4} {r.three_phase // 10**4}" for r in kerala.rows]
    assert rows == [" ".join(row.split()) for row in re.split(r"[|\n]", KERALA_FIXED.strip())]
    assert isinstance(bihar, t.FixedByDemand)
    assert (bihar.per_kw, bihar.least_percent_of_contract) == (800_000, 75)
    assert (bihar.excess_above_percent_of_contract, bihar.excess_multiplier) == (105, 2)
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
    assert [p.rate for p in t.load("bihar-ds2").per_unit] == [-2500]
    assert [p.rate for p in t.load("maharashtra-lt1b").per_unit] == [16_000]


def test_maharashtra_totals_agree_with_the_order() -> None:
    """The order also prints energy plus wheeling. One of its four totals is a paisa higher."""
    tariff = t.load("maharashtra-lt1b")
    totals = [s.rate + tariff.per_unit[0].rate for s in tariff.units.each_slab]
    printed = (55_600, 124_000, 166_400, 191_300)
    assert [p - x for p, x in zip(printed, totals, strict=True)] == [0, 0, 100, 0]


def test_solar_schemes_match_a_second_reading() -> None:
    scaled, billing, old = t.load("kerala-lt1").solar
    assert isinstance(scaled, t.NetMetering) and isinstance(scaled.netting, t.Scaled)
    netting = scaled.netting
    assert netting.into_bank == {"solar": 100, "peak": 133, "off_peak": 117}
    assert netting.out_of_bank == {"solar": 100, "peak": 75, "off_peak": 85}
    assert netting.use_order == ("solar", "off_peak", "peak")
    assert (netting.unscaled_up_to_kw, netting.monthly_charge_percent) == (2, 2)
    periods = sorted((p.start, p.end, z.id) for z in netting.zones for p in z.periods)
    assert periods == [
        (0, 480, "off_peak"),
        (480, 1080, "solar"),
        (1080, 1410, "peak"),
        (1410, 1440, "off_peak"),
    ]
    assert scaled.year_end.rate == 27_900
    assert isinstance(billing, t.NetBilling) and billing.peak is not None
    assert billing.export_rate == 30_700
    assert (billing.peak.start, billing.peak.end, billing.peak.percent) == (1080, 1410, 150)
    assert isinstance(old, t.NetMetering)
    assert (scaled.time_of_day, old.time_of_day) == (True, False)
    (bihar, other), (maharashtra,) = t.load("bihar-ds2").solar, t.load("maharashtra-lt1b").solar
    assert isinstance(bihar, t.NetMetering) and isinstance(maharashtra, t.NetMetering)
    assert isinstance(other, t.NetMetering) and isinstance(other.netting, t.AnyHour)
    assert bihar.netting == t.SameZone(kind="same_zone", rest_counts_as="off_peak")
    assert [s.year_end.kind for s in (old, bihar, maharashtra)] == ["unknown", "lapses", "unknown"]


def test_the_kerala_dispute_states_both_sides_with_dates() -> None:
    for scheme in t.load("kerala-lt1").solar:
        assert scheme.status.state == "disputed"
        assert len({p.as_of for p in scheme.status.positions}) == 2


def test_bihar_holds_both_readings_of_its_solar_rule() -> None:
    schemes = t.load("bihar-ds2").solar
    assert [s.status.state for s in schemes] == ["unclear", "unclear"]
    assert schemes[0].status == schemes[1].status


def test_dates() -> None:
    kerala, bihar = t.load("kerala-lt1"), t.load("bihar-ds2")
    assert kerala.applies_on(date(2027, 3, 31)) and not kerala.applies_on(date(2027, 4, 1))
    assert bihar.applies_on(date(2026, 4, 1)) and not bihar.applies_on(date(2026, 3, 31))


def refuse(change: Callable[[dict[str, Any]], object], message: str) -> None:
    data = raw()
    change(data)
    with pytest.raises((ValidationError, ValueError), match=message):
        t.parse(json.dumps(data), t.sources())


BAD: list[tuple[Callable[[dict[str, Any]], object], str]] = [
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
            cite=[{"source": "kserc-solar-2020", "page": 1, "where": "Copy"}]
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
    (lambda d: d["solar"][2]["netting"]["cancel_order"].pop(), "every zone once"),
    (lambda d: d["solar"][0]["year_end"].pop("rate"), "year-end rate"),
    (lambda d: d.update(valid_to="2020-01-01"), "ends before it starts"),
    (lambda d: d.update(duty=None), "list it as missing"),
]


@pytest.mark.parametrize(("change", "message"), BAD, ids=[f"{i}" for i in range(len(BAD))])
def test_bad_files_are_refused(change: Callable[[dict[str, Any]], object], message: str) -> None:
    refuse(change, message)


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
