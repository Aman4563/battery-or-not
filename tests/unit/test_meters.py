"""Reading the meters' files. Every file here is made by hand."""

from pathlib import Path

import pytest

from batteryornot.meters import DAYS, READINGS, names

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
    with pytest.raises(ValueError, match="header"):
        names(file(tmp_path, f"{ROW},m1", header=header))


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
