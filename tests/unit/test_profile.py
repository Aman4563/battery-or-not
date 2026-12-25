"""What is said about the real homes. All homes here are made up, but for the test of the page."""

import re
from calendar import monthrange
from pathlib import Path

from batteryornot import listing
from batteryornot.listing import City, Group, Home
from batteryornot.profile import bands, monthly, profile
from batteryornot.real_homes import FEW_HOURS, LONG_GAP, MONTHS, SOURCE_ENDS, HomeLoad
from batteryornot.screening import Screened, Verdict


def load(*units: float, cuts: int = 0) -> HomeLoad:
    """A home that uses the same in every hour of a month. The units are for each month."""
    wh: list[int] = []
    for month, one in zip(MONTHS, units, strict=True):
        hours = 24 * monthrange(*month)[1]
        whole = round(one * 1000)
        wh += [whole // hours + (i < whole % hours) for i in range(hours)]
    grid = tuple(i >= cuts for i in range(len(wh)))
    return HomeLoad(tuple(wh), grid, 87, 3, assumed_on=40, off_ignored=50, on_lost=20)


ON_THE_LINES = load(50.0, 50.001, 100, 101, 250, 251, 300, 301, 500, 501, 2, 1234.567)


def test_the_units_of_each_month_are_added_up() -> None:
    assert monthly(ON_THE_LINES)[:4] == (50_000, 50_001, 100_000, 101_000)
    assert monthly(ON_THE_LINES)[-1] == 1_234_567


def test_a_line_belongs_to_the_months_below_it() -> None:
    """A tariff's rate up to 50 units holds for exactly 50 units as well."""
    names = ("up to 50", "50 to 100", "100 to 250", "250 to 300", "300 to 500", "over 500")
    assert bands([ON_THE_LINES]) == dict.fromkeys(names, 2)


def test_every_month_of_every_home_is_in_one_band() -> None:
    assert sum(bands([load(*[60] * 12), load(*[600] * 12)]).values()) == 24


def listed(number: int, city: City, group: Group) -> Home:
    return Home(home=f"home-{number:03}", city=city, group=group, hash=f"{number:064}")


HOMES = (
    listed(1, "Bareilly", "tuning"),
    listed(2, "Bareilly", "tuning"),
    listed(3, "Bareilly", "test"),
    listed(4, "Mathura", "validation"),
)
GAP, ENDS, FINE = frozenset({LONG_GAP}), frozenset({SOURCE_ENDS}), frozenset[str]()
VERDICTS = {
    "home-001": Verdict(GAP, FINE),
    "home-002": Verdict(GAP | {FEW_HOURS}, GAP),
    "home-003": Verdict(GAP, FINE),
    "home-004": Verdict(GAP, ENDS),
}


YEAR = load(*[72] * 11, 144, cuts=12)


def test_the_tables_count_homes_by_city_and_group_under_both_versions_of_the_rules() -> None:
    found = Screened(VERDICTS, {}, {"home-001": YEAR})
    text = list(profile(HOMES, found))
    rows = [line for line in text if line.startswith(("| Homes", "| **Can be", "| No: "))]
    head = "| | Bareilly tuning | Bareilly test | Mathura validation | All |"
    assert text.count(head) == 2
    assert rows == [
        "| Homes | 2 | 1 | 1 | 4 |",
        "| **Can be used** | 0 | 0 | 0 | **0** |",
        f"| No: {LONG_GAP} | 2 | 1 | 1 | 4 |",
        f"| No: {FEW_HOURS} | 1 | 0 | 0 | 1 |",
        "| Homes | 2 | 1 | 1 | 4 |",
        "| **Can be used** | 1 | 1 | 0 | **2** |",
        f"| No: {LONG_GAP} | 1 | 0 | 0 | 1 |",
        f"| No: {SOURCE_ENDS} | 0 | 0 | 1 | 1 |",
    ]


def test_only_usable_tuning_homes_are_described() -> None:
    """Twelve hours count as a cut, with 700 of their 720 minutes off. Elsewhere 50 were off, and 40
    have no record.
    """
    found = Screened(VERDICTS, {}, {"home-001": YEAR})
    described = [line for line in profile(HOMES, found) if line.startswith("| home-")]
    assert described == ["| home-001 | 936 | 72 to 144 | 0.2 | 1.0% | 3 | 12.5 | 12 | 0.7 |"]


def test_without_a_usable_tuning_home_the_tables_end_there() -> None:
    text = list(profile(HOMES, Screened(VERDICTS, {}, {})))
    assert text[-1] == "No tuning home can be used, so there is none to describe."


def test_a_home_that_is_kept_apart_is_never_shown_as_a_tuning_home() -> None:
    """Later the years of validation and test homes are opened too, and may be among the loads."""
    tuning, others = {"home-001": YEAR}, {"home-003": YEAR, "home-004": YEAR}
    assert {home.group for home in HOMES if home.home in others} == {"test", "validation"}

    def shown(loads: dict[str, HomeLoad]) -> list[str]:
        return list(profile(HOMES, Screened(VERDICTS, {}, loads)))

    assert shown(tuning | others) == shown(tuning)
    assert shown(others) == shown({})


def test_the_page_describes_no_home_that_is_kept_apart() -> None:
    page = Path(__file__).resolve().parents[2] / "docs" / "data-profile.md"
    text = page.read_text(encoding="utf-8")
    group = {home.home: home.group for home in listing.homes()}
    described = re.findall(r"^\| (home-\d+) ", text, re.MULTILINE)
    assert {group[home] for home in described} == {"tuning"}
    assert "| Homes | 28 | 9 | 9 | 22 | 8 | 8 | 84 |" in text
