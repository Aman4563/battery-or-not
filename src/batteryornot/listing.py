"""The files with real homes, and the list that says which group each meter is in.

The list was made from the names of the meters alone, before any reading was opened. It holds no
name. A meter is found in it by the hash that puts the meters in order.
"""

import hashlib
from collections.abc import Mapping
from datetime import date
from functools import cache
from pathlib import Path
from typing import Literal

from pydantic import Field

from batteryornot.meters import Refused, names
from batteryornot.real_homes import SALT, groups
from batteryornot.tariff import Model

DATA = Path(__file__).with_name("data")
City = Literal["Bareilly", "Mathura"]
Group = Literal["tuning", "validation", "test"]


class File(Model):
    """One file, as it was when the groups were made."""

    name: str
    city: City
    holds: Literal["readings", "days"]
    """A row for every three minutes, or a sum for every day."""
    bytes: int = Field(gt=0)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    md5: str = Field(pattern=r"^[0-9a-f]{32}$")
    """The official archive states its sums in this form."""
    official: str
    """What could be compared with the official archive so far."""


class Sources(Model):
    title: str
    official: str = Field(pattern=r"^https://")
    copied_from: str = Field(pattern=r"^https://")
    licence: str
    fetched: date
    note: str
    files: tuple[File, ...]


@cache
def sources() -> Sources:
    """The lock on the files: nothing is read from one that isn't exactly the same."""
    return Sources.model_validate_json((DATA / "files.json").read_text(encoding="utf-8"))


def checked(folder: Path) -> dict[Path, City]:
    """The files in the folder and the city of each, if they are the locked ones and no others."""
    if not folder.is_dir():
        raise Refused(f"no folder {folder}: docs/real-homes.md says where the files come from")
    known = {file.name: file for file in sources().files}
    there = {path.name for path in folder.iterdir() if not path.name.startswith(".")}
    for name in sorted(there - known.keys()):
        raise Refused(f"{name} is not in the lock")
    for name, file in known.items():
        if name not in there:
            raise Refused(f"{name} is missing")
        path = folder / name
        with path.open("rb") as opened:
            same = path.stat().st_size == file.bytes and (
                hashlib.file_digest(opened, "sha256").hexdigest() == file.sha256
            )
        if not same:
            raise Refused(f"{name} is not the file that the groups were made from")
    return {folder / name: file.city for name, file in known.items()}


def holding(what: Literal["readings", "days"], folder: Path) -> dict[Path, City]:
    """The checked files with a row for every three minutes, or those with a sum for every day."""
    hold = {file.name for file in sources().files if file.holds == what}
    return {path: city for path, city in checked(folder).items() if path.name in hold}


class Home(Model):
    home: str = Field(pattern=r"^home-\d{3}$")
    city: City
    group: Group
    hash: str = Field(pattern=r"^[0-9a-f]{64}$")


def place(meter: str) -> str:
    """What puts the meters in order, worked out as `real_homes.groups` does."""
    return hashlib.sha256(f"{SALT}|{meter}".encode()).hexdigest()


def meters(files: Mapping[Path, City]) -> tuple[dict[str, City], dict[str, int]]:
    """Every meter and its city, and how many rows of each file were left out."""
    cities: dict[str, City] = {}
    left_out: dict[str, int] = {}
    for path, city in files.items():
        found = names(path)
        left_out[path.name] = found.left_out
        for meter in found.meters:
            if cities.setdefault(meter, city) != city:
                raise Refused(f"{path.name}: a meter is in two cities")
    return cities, left_out


def listed(cities: Mapping[str, City]) -> tuple[Home, ...]:
    """The list, from the names. The rule is `real_homes.groups`."""
    whole = groups(cities)
    parts: tuple[tuple[Group, tuple[str, ...]], ...] = (
        ("tuning", whole.tuning),
        ("validation", whole.validation),
        ("test", whole.test),
    )
    found = (
        Home(home=whole.names[meter], city=cities[meter], group=group, hash=place(meter))
        for group, inside in parts
        for meter in inside
    )
    return tuple(sorted(found, key=lambda home: home.home))


class Listing(Model):
    note: str
    homes: tuple[Home, ...]


@cache
def homes() -> tuple[Home, ...]:
    """The list as it was committed before any reading was opened."""
    return Listing.model_validate_json((DATA / "homes.json").read_text(encoding="utf-8")).homes
