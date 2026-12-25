"""The list of real homes and the sums of their files. The files made here are made up."""

import re
import subprocess
from collections import Counter
from functools import cache
from hashlib import md5, sha256
from pathlib import Path

import pytest
from typer.testing import CliRunner

from batteryornot import listing
from batteryornot.cli import app
from batteryornot.listing import (
    File,
    Home,
    checked,
    holding,
    homes,
    listed,
    place,
    sources,
)
from batteryornot.meters import DAYS, READINGS, Refused
from batteryornot.real_homes import groups

ROOT = Path(__file__).resolve().parents[2]
CITIES = {f"m{i}": "Mathura" for i in range(23)} | {f"b{i}": "Bareilly" for i in range(31)}


def test_the_list_says_what_the_rule_says() -> None:
    whole = groups(CITIES)
    found = {home.hash: home for home in listed(CITIES)}
    assert len(found) == len(CITIES)
    for group in ("tuning", "validation", "test"):
        for meter in getattr(whole, group):
            home = found[place(meter)]
            assert (home.home, home.city, home.group) == (
                whole.names[meter],
                CITIES[meter],
                group,
            )


def test_the_list_shows_no_name() -> None:
    text = "".join(home.model_dump_json() for home in listed(CITIES))
    assert not [meter for meter in CITIES if re.search(rf"\b{meter}\b", text)]


def test_the_committed_list_follows_the_rule() -> None:
    """The names aren't needed for this: the hashes give the order, and the order the groups."""
    found = homes()
    assert [home.hash for home in found] == sorted(home.hash for home in found)
    assert [home.home for home in found] == [f"home-{i:03}" for i in range(1, len(found) + 1)]
    for city in {home.city for home in found}:
        inside = [home.group for home in found if home.city == city]
        fifth = round(len(inside) / 5)
        rest = len(inside) - 2 * fifth
        assert inside == ["validation"] * fifth + ["test"] * fifth + ["tuning"] * rest


def meters_named(folder: Path, files: list[str], hashes: set[str]) -> list[str]:
    """Where a word is the name of a listed meter. GitHub's logs are public, so the name itself
    never gets out of here, not even as part of a file's name.
    """

    @cache
    def is_meter(word: str) -> bool:
        return place(word) in hashes

    def named(text: str) -> bool:
        return any(map(is_meter, re.findall(r"\w+", text)))

    found = []
    for number, name in enumerate(files, 1):
        shown = f"file {number} of the list, in its own name" if named(name) else name
        if shown != name:
            found.append(shown)
        lines = (folder / name).read_text(encoding="utf-8").splitlines()
        found += [f"{shown}, line {at}" for at, line in enumerate(lines, 1) if named(line)]
    return found


def public_files() -> list[str]:
    listing = ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"]
    names = subprocess.run(listing, cwd=ROOT, capture_output=True, check=True).stdout.decode()
    return [name for name in names.split("\0") if name and (ROOT / name).is_file()]


def test_no_meter_is_named_in_the_repository() -> None:
    """Every word of every file is hashed and looked for in the list. The names of the files are not
    kept here, because a failing test can show its variables.
    """
    count = len(public_files())
    assert count > 50
    found = meters_named(ROOT, public_files(), {home.hash for home in homes()})
    assert not found, "a meter is named here: " + "; ".join(found)


def test_a_named_meter_is_reported_by_file_and_line_and_never_by_its_name(tmp_path: Path) -> None:
    (tmp_path / "notes.md").write_text("nothing\nthe meter m1, and m1 again\nm11 is none\n")
    (tmp_path / "m2.txt").write_text("m1\n")
    hashes = {place("m1"), place("m2")}
    assert meters_named(tmp_path, ["notes.md", "m2.txt"], hashes) == [
        "notes.md, line 2",
        "file 2 of the list, in its own name",
        "file 2 of the list, in its own name, line 1",
    ]


def test_every_file_is_locked_once() -> None:
    files = sources().files
    assert len({file.name for file in files}) == len(files) == 8
    assert Counter((file.city, file.holds) for file in files) == {
        ("Bareilly", "readings"): 3,
        ("Bareilly", "days"): 1,
        ("Mathura", "readings"): 3,
        ("Mathura", "days"): 1,
    }


def made_up(folder: Path) -> tuple[File, ...]:
    row = "2020-05-01 00:00:00,0.002,240.10,0.10,50.01"
    texts = {
        "a.csv": ("Mathura", ",".join(READINGS), f"{row},m1", f"{row},m2"),
        "b.csv": ("Mathura", ",".join(DAYS), "m1,2020-05-01,2.5", "m3,2020-05-01,2.5"),
        "c.csv": ("Bareilly", ",".join(READINGS), f"{row},b1"),
    }
    files = []
    for name, (city, *lines) in texts.items():
        data = "".join(f"{line}\r\n" for line in lines).encode()
        (folder / name).write_bytes(data)
        about = {"name": name, "city": city, "bytes": len(data), "official": "made up"}
        about["holds"] = "days" if name == "b.csv" else "readings"
        about["sha256"], about["md5"] = sha256(data).hexdigest(), md5(data).hexdigest()  # noqa: S324
        files.append(File.model_validate(about))
    return tuple(files)


@pytest.fixture
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Three made-up files, and a lock for them."""
    lock = sources().model_copy(update={"files": made_up(tmp_path)})
    monkeypatch.setattr(listing, "sources", lambda: lock)
    return tmp_path


def test_files_that_match_the_lock_are_taken(folder: Path) -> None:
    (folder / ".DS_Store").touch()
    cities = {"a.csv": "Mathura", "b.csv": "Mathura", "c.csv": "Bareilly"}
    assert checked(folder) == {folder / name: city for name, city in cities.items()}


def test_files_with_a_sum_for_each_day_hold_no_readings(folder: Path) -> None:
    readings = {folder / "a.csv": "Mathura", folder / "c.csv": "Bareilly"}
    assert holding("readings", folder) == readings
    assert holding("days", folder) == {folder / "b.csv": "Mathura"}


def test_a_changed_a_missing_and_an_unknown_file_are_refused(folder: Path) -> None:
    (folder / "d.csv").touch()
    with pytest.raises(Refused, match=r"d\.csv is not in the lock"):
        checked(folder)
    (folder / "d.csv").unlink()
    whole = (folder / "a.csv").read_bytes()
    row = len(whole) // 3
    for other in (whole[:-10], whole[:-row], whole.replace(b"0.002", b"0.003"), b""):
        (folder / "a.csv").write_bytes(other)
        with pytest.raises(Refused, match=r"a\.csv is not the file"):
            checked(folder)
    (folder / "a.csv").unlink()
    with pytest.raises(Refused, match=r"a\.csv is missing"):
        holding("readings", folder)


def test_the_list_can_be_made_again_from_the_files(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cities = {"m1": "Mathura", "m2": "Mathura", "m3": "Mathura", "b1": "Bareilly"}
    monkeypatch.setattr(listing, "homes", lambda: listed(cities))
    command = ["homes", "list", "--folder", str(folder)]
    found = CliRunner().invoke(app, command)
    assert found.exit_code == 0, found.output
    assert "Mathura: 3 meters" in found.output
    assert "Bareilly: 1 meter\n" in found.output
    assert not re.search(r"\b[mb]\d\b", found.output)

    monkeypatch.setattr(listing, "homes", lambda: listed(cities | {"m4": "Mathura"}))
    found = CliRunner().invoke(app, command)
    assert found.exit_code == 1
    assert "not the committed list" in found.output

    (folder / "a.csv").unlink()
    found = CliRunner().invoke(app, command)
    assert (found.exit_code, found.output) == (1, "a.csv is missing\n")

    found = CliRunner().invoke(app, ["homes", "list", "--folder", str(folder / "none")])
    assert found.exit_code == 1
    assert "docs/real-homes.md says where the files come from" in found.output


def test_a_meter_in_two_cities_is_refused(tmp_path: Path) -> None:
    made_up(tmp_path)
    with pytest.raises(Refused, match="two cities") as caught:
        listing.meters({tmp_path / "a.csv": "Mathura", tmp_path / "b.csv": "Bareilly"})
    assert "m1" not in str(caught.value)


def test_a_home_holds_nothing_but_its_name_city_group_and_hash() -> None:
    assert set(Home.model_fields) == {"home", "city", "group", "hash"}
