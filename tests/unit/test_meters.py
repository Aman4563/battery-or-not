"""Reading the meters' files. Every file here is made by hand."""

import tracemalloc
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from batteryornot.meters import DAYS, READINGS, Day, days, names, read
from batteryornot.real_homes import INDIA, Reading

HEADER = ",".join(READINGS)
ROW = "2020-05-01 00:00:00,0.002,240.10,0.10,50.01"


def file(folder: Path, *rows: str, header: str = HEADER, end: str = "\r\n") -> Path:
    """A made-up file whose lines end like those of the real ones."""
    path = folder / "made-up.csv"
    path.write_bytes("".join(line + end for line in (header, *rows)).encode())
    return path


def test_names_come_from_the_meter_column_alone(tmp_path: Path) -> None:
    found = names(file(tmp_path, f"{ROW},m1", f"{ROW},m2", f"{ROW},m1"))
    assert found.meters == {"m1", "m2"}
    assert found.left_out == 0


def test_the_daily_files_have_the_name_first(tmp_path: Path) -> None:
    found = names(file(tmp_path, "m1,2020-05-01,3.2", "m2,2020-05-01,1.1", header=",".join(DAYS)))
    assert found.meters == {"m1", "m2"}


def test_a_name_is_taken_exactly_as_the_file_gives_it(tmp_path: Path) -> None:
    assert names(file(tmp_path, f"{ROW},m1", f"{ROW}, m1", f"{ROW},M1")).meters == {
        "m1",
        " m1",
        "M1",
    }


@pytest.mark.parametrize("end", ["\r\n", "\n"])
def test_a_line_end_is_no_part_of_a_name(tmp_path: Path, end: str) -> None:
    assert names(file(tmp_path, f"{ROW},m1", end=end)).meters == {"m1"}


@pytest.mark.parametrize(
    "broken",
    ["2020-05-01 00:00:00,0.002,m9", f"{ROW},1,m9", f"{ROW},", f'{ROW},"m9"', "", HEADER],
    ids=["too short", "too long", "no name", "quoted", "empty", "header again"],
)
def test_a_broken_row_makes_no_new_meter(tmp_path: Path, broken: str) -> None:
    """One more meter would move homes between the groups."""
    found = names(file(tmp_path, f"{ROW},m1", broken, f"{ROW},m2"))
    assert found.meters == {"m1", "m2"}
    assert found.left_out == 1


def test_a_name_that_was_cut_off_makes_no_new_meter(tmp_path: Path) -> None:
    path = file(tmp_path, f"{ROW},m1", f"{ROW},m12")
    path.write_bytes(path.read_bytes()[:-3])
    found = names(path)
    assert found.meters == {"m1"}
    assert found.left_out == 1


@pytest.mark.parametrize(
    "header",
    [
        HEADER.replace("t_kWh", "t_Wh"),
        HEADER + ",phase",
        HEADER.replace("t_kWh,", ""),
        ",".join(reversed(READINGS)),
        "\ufeff" + HEADER,
        "",
    ],
    ids=["renamed", "one more", "one less", "another order", "a mark in front", "empty"],
)
def test_a_changed_header_is_refused(tmp_path: Path, header: str) -> None:
    path = file(tmp_path, f"{ROW},m1", header=header)
    with pytest.raises(ValueError, match="header"):
        names(path)
    with pytest.raises(ValueError, match="header"):
        readings(path)


def test_a_file_without_a_header_is_refused_without_showing_its_first_row(tmp_path: Path) -> None:
    """That row may be of a home that is kept apart."""
    with pytest.raises(ValueError, match="header") as caught:
        names(file(tmp_path, f"{ROW},m1", header="2020-05-01 00:00:00,0.777,241.11,0.33,49.99,m7"))
    for shown in ("0.777", "241.11", "0.33", "49.99", "m7"):
        assert shown not in str(caught.value)


def test_an_empty_file_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "empty.csv"
    path.touch()
    with pytest.raises(ValueError, match="header"):
        names(path)


def readings(path: Path) -> list[tuple[str, Reading]]:
    return list(read(path, INDIA))


def reading(minute: int = 0, wh: float | None = 2.0, supply: bool | None = True) -> Reading:
    return Reading(datetime(2020, 5, 1, 0, minute, tzinfo=INDIA), 3, wh, supply)


def test_a_row_becomes_the_use_of_three_minutes_in_watt_hours(tmp_path: Path) -> None:
    path = file(tmp_path, f"{ROW},m1", "2020-05-01 00:03:00,0.019,0.00,0.00,0.00,m2")
    assert readings(path) == [("m1", reading()), ("m2", reading(3, 19.0, supply=False))]


def test_an_empty_value_is_no_value_and_not_zero(tmp_path: Path) -> None:
    path = file(
        tmp_path,
        "2020-05-01 00:00:00,,240.10,0.10,50.01,m1",
        "2020-05-01 00:03:00,0.002,,0.10,50.01,m1",
        "2020-05-01 00:06:00,,,,,m1",
    )
    assert [one for _, one in readings(path)] == [
        reading(0, None),
        reading(3, supply=None),
        reading(6, None, supply=None),
    ]


@pytest.mark.parametrize("text", ["NA", "#REF!", "0.0x2", "nan", "inf", "-inf", "1e999", " "])
def test_text_in_a_number_is_no_value(tmp_path: Path, text: str) -> None:
    path = file(
        tmp_path,
        f"2020-05-01 00:00:00,{text},240.10,0.10,50.01,m1",
        f"2020-05-01 00:03:00,0.002,{text},0.10,50.01,m1",
    )
    assert [one for _, one in readings(path)] == [reading(0, None), reading(3, supply=None)]


def test_use_below_zero_is_handed_on_and_is_no_good_reading(tmp_path: Path) -> None:
    path = file(tmp_path, "2020-05-01 00:00:00,-0.002,240.10,0.10,50.01,m1")
    [(_, found)] = readings(path)
    assert found.wh == -2.0
    assert not found.good


def test_repeated_and_overlapping_rows_are_handed_on_as_they_are(tmp_path: Path) -> None:
    """What they are worth is decided by the rules, which count one that came twice once."""
    late = ROW.replace("00:00:00", "00:01:00")
    other = ROW.replace("0.002", "0.003")
    path = file(tmp_path, *(f"{row},m1" for row in (ROW, ROW, late, other)))
    assert [one for _, one in readings(path)] == [reading(), reading(), reading(1), reading(0, 3.0)]


BROKEN = {
    "too short": "2020-05-01 00:00:00,0.777,241.11,m7",
    "too long": "2020-05-01 00:00:00,0.777,241.11,0.33,49.99,m7,1",
    "no name": "2020-05-01 00:00:00,0.777,241.11,0.33,49.99,",
    "quoted": '2020-05-01 00:00:00,0.777,241.11,0.33,49.99,"m7"',
    "empty": "",
    "no time": ",0.777,241.11,0.33,49.99,m7",
    "another time format": "01/05/2020 00:00:00,0.777,241.11,0.33,49.99,m7",
    "a time zone": "20200501T0000+00:00,0.777,241.11,0.33,49.99,m7",
    "a day without a time": "2020-05-01,0.777,241.11,0.33,49.99,m7",
    "no such day": "2020-02-30 00:00:00,0.777,241.11,0.33,49.99,m7",
    "header again": HEADER,
}


@pytest.mark.parametrize("broken", BROKEN.values(), ids=BROKEN.keys())
def test_a_row_that_cannot_be_read_stops_the_reading_and_is_not_shown(
    tmp_path: Path, broken: str
) -> None:
    """It may belong to a home that is kept apart, so only its line is named."""
    with pytest.raises(ValueError, match=r"^made-up\.csv, line 3: ") as caught:
        readings(file(tmp_path, f"{ROW},m1", broken, f"{ROW},m2"))
    for shown in ("0.777", "241.11", "0.33", "49.99", "m7", "2020"):
        assert shown not in str(caught.value)
    assert caught.value.__cause__ is None
    assert caught.value.__suppress_context__ or caught.value.__context__ is None


@pytest.mark.parametrize("lost", [1, 2, 3, 30, 48])
def test_a_file_that_was_cut_off_in_the_middle_is_refused(tmp_path: Path, lost: int) -> None:
    """A cut exactly between two rows can't be seen here. The sums in the lock show it."""
    path = file(tmp_path, f"{ROW},m1", f"{ROW},m12")
    path.write_bytes(path.read_bytes()[:-lost])
    with pytest.raises(ValueError, match="line 3: "):
        readings(path)


def test_nothing_is_read_while_it_is_open_which_time_the_files_are_in(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="which time"):
        list(read(file(tmp_path, f"{ROW},m1"), None))


def test_the_time_is_turned_into_indian_time(tmp_path: Path) -> None:
    [(_, found)] = read(file(tmp_path, "2020-03-31 18:30:00,0.002,240.10,0.10,50.01,m1"), UTC)
    assert found.start == datetime(2020, 4, 1, tzinfo=INDIA)
    assert found.start.utcoffset() == INDIA.utcoffset(None)


def test_the_daily_files_hold_no_readings(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="header"):
        readings(file(tmp_path, "m1,2020-05-01,3.2", header=",".join(DAYS)))


def test_a_daily_file_is_read_as_strictly(tmp_path: Path) -> None:
    header = ",".join(DAYS)
    path = file(tmp_path, "m1,2020-05-01,3.2", "m1,2020-05-02,", header=header)
    assert list(days(path)) == [
        Day("m1", date(2020, 5, 1), 3.2),
        Day("m1", date(2020, 5, 2), None),
    ]
    for broken in ("m7,2020-05-01", ",2020-05-01,0.777", "m7,01/05/2020,0.777", header):
        with pytest.raises(ValueError, match=r"^made-up\.csv, line 2: ") as caught:
            list(days(file(tmp_path, broken, header=header)))
        assert "m7" not in str(caught.value)
        assert "0.777" not in str(caught.value)
    with pytest.raises(ValueError, match="header"):
        list(days(file(tmp_path, f"{ROW},m1")))


def most_memory(path: Path) -> int:
    tracemalloc.start()
    try:
        for _ in read(path, INDIA):
            pass
        return tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()


def test_a_long_file_takes_no_more_memory_than_a_short_one(tmp_path: Path) -> None:
    (tmp_path / "short").mkdir()
    (tmp_path / "long").mkdir()
    short = file(tmp_path / "short", *[f"{ROW},m1"] * 1_000)
    long = file(tmp_path / "long", *[f"{ROW},m1"] * 100_000)
    assert long.stat().st_size > 4_000_000
    assert most_memory(long) < most_memory(short) + 100_000
