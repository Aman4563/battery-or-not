"""Make whole years of made-up homes and what each costs in Python, for TypeScript to match.

One case a line, as JSON, to a pipe. The homes are made up and the amounts mean nothing: nothing
here is kept or shown. A case only ever tells "equal" or "different".

Run by `web/test/yearly.test.ts`. A number after its name makes fewer homes, to try it out.
"""

import json
import os
import random
import sys
from collections.abc import Iterator
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, replace
from datetime import datetime

from answer_cases import FOUND, shown
from engine_cases import Case, outcome, plain, random_battery, random_home, random_year

from batteryornot.answer import Results, answer
from batteryornot.bill import Home, ways
from batteryornot.home import Battery, HomeYear
from batteryornot.tariff import load, tariff_ids
from batteryornot.yearly import RUNS, name_of, yearly

HOMES = 207
"""Shared evenly between the tariffs and schemes, a home without solar counting as one."""
EVERY_RUN = 27
"""The homes that go through the whole list. The others take each run without a battery, and some
with one.
"""
SOME = 6
APRIL = datetime(2026, 4, 1)

SCHEMES = [
    (tariff_id, scheme)
    for tariff_id in tariff_ids()
    for scheme in (None, *(s.id for s in load(tariff_id).solar))
]
ALONE = [index for index, rule in enumerate(RUNS) if not rule.battery]
WITH = [index for index, rule in enumerate(RUNS) if rule.battery]


def told(results: tuple[Results, ...]) -> list[Case]:
    names = ("reading", "scheme", "disputed", "rules", "left_out", "cuts")
    return [
        {name: getattr(one, name) for name in names}
        | {
            "without": {name: asdict(option) for name, option in one.without.items()},
            "battery": [asdict(run) for run in one.battery],
            "missing": [gap.item for gap in one.missing],
            "contract": one.contract and asdict(one.contract),
        }
        for one in results
    ]


def case(
    tariff_id: str, home: Home, battery: Battery, made: HomeYear, listed: list[int]
) -> tuple[Case, bool]:
    tariff = load(tariff_id)
    given = {
        "kind": "home",
        "tariff": tariff_id,
        "home": plain(home),
        "battery": plain(battery),
        "made": plain(made),
        "runs": listed,
    }

    def work() -> Case:
        found = yearly(home, battery, tariff, made, [RUNS[index] for index in listed])
        size = battery.capacity_wh
        said = answer(found, FOUND.range(), size, simulated=made.simulated)
        return {"results": told(found), "answer": shown(said)}

    expect = outcome(work)
    return given | {"expect": expect}, "refused" not in expect


def one_home(index: int) -> str:
    """A home that can have a bill, on the tariff and scheme that are next in line."""
    rng = random.Random(f"year {index}")  # noqa: S311
    tariff_id, scheme = SCHEMES[index % len(SCHEMES)]
    while True:
        home = random_home(tariff_id, scheme, rng)
        if tariff_id == "bihar-ds2" and index % 2:
            # A contract that many homes are above, so that a bigger one can be cheaper.
            small = rng.choice((1500, 2000, 3000, 4000))
            home = replace(home, contract_w=small, solar_w=min(home.solar_w, small))
        if isinstance(outcome(lambda: ways(home, load(tariff_id), APRIL.date())), tuple):  # noqa: B023
            break
    lengths = (15,) if index % 40 == 39 else (30,) if index % 10 == 9 else (60,)
    made = random_year(f"{index}", APRIL, rng, 12, lengths)
    listed = ALONE + WITH
    if index >= EVERY_RUN:
        # Every run of the list comes up in turn, whatever the tariff.
        turn = index // len(SCHEMES) * SOME
        listed = ALONE + sorted({WITH[(turn + k) % len(WITH)] for k in range(SOME)})
    found, _ = case(tariff_id, home, random_battery(rng), made, listed)
    return json.dumps(found, separators=(",", ":"))


def refused_cases() -> Iterator[Case]:
    """What no year can be worked out for, and in which words."""
    rng = random.Random(4)  # noqa: S311
    home, battery = Home("three_phase", 5000, on_time_of_day=True), Battery(5000, 2500)
    solar = replace(home, solar_w=3000, scheme="kerala-2025-net-billing")
    whole = random_year("whole", APRIL, rng, 12, (60,))
    for tariff_id, one, size, made in (
        ("bihar-ds2", home, battery, random_year("short", APRIL, rng, 11, (60,))),
        ("bihar-ds2", home, battery, random_year("long", APRIL, rng, 13, (60,))),
        ("bihar-ds2", home, battery, random_year("late", datetime(2026, 5, 1), rng, 12, (60,))),
        ("bihar-ds2", home, battery, replace(whole, start=datetime(2025, 4, 1))),
        ("bihar-ds2", home, Battery(0, 0), whole),
        ("bihar-ds2", home, Battery(5000, 0), whole),
        ("bihar-ds2", solar, battery, whole),
        ("bihar-ds2", replace(home, on_time_of_day=False), battery, whole),
        ("kerala-lt1", replace(solar, solar_w=999), battery, whole),
    ):
        found, fits = case(tariff_id, one, size, made, ALONE[:1])
        if fits:
            raise ValueError("this home was to be refused")
        yield found


def main() -> None:
    homes = int(sys.argv[1]) if len(sys.argv) > 1 else HOMES
    listed = [{"rule": plain(rule), "name": name_of(rule)} for rule in RUNS]
    print(json.dumps({"kind": "runs", "expect": listed}))
    workers = os.cpu_count() if os.environ.get("CI") else 1
    with ProcessPoolExecutor(workers) as pool:
        # The homes are begun at once, while this process works out the refusals.
        lines = pool.map(one_home, range(homes))
        for refused in refused_cases():
            print(json.dumps(refused, separators=(",", ":")))
        for line in lines:
            print(line)


if __name__ == "__main__":
    main()
