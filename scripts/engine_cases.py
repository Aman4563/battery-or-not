"""Make random cases and what the Python engine says about each, for the TypeScript engine to match.

One case a line, as JSON, to a pipe. The homes are made up and the amounts mean nothing: nothing
here is kept or shown. A case only ever tells "equal" or "different".

Run by `web/test/equal.test.ts`.
"""

import json
import random
import sys
from calendar import monthrange
from collections.abc import Iterator, Sequence
from dataclasses import asdict, dataclass, fields, is_dataclass, replace
from datetime import date, datetime, timedelta
from typing import Any

from pydantic import BaseModel

from batteryornot.bill import Bank, Choices, Home, bill, settle, ways
from batteryornot.home import NO_BATTERY, Battery, HomeYear, Session
from batteryornot.meter import Readings, Step, day_bounds, read_meter
from batteryornot.rules import (
    CAR_TIMES,
    DRAWS,
    EVENINGS,
    FILL_LEVELS,
    FILLS,
    RULES,
    UNITS,
    Rule,
    tune,
)
from batteryornot.sim import Action, Run, View, score, simulate
from batteryornot.tariff import Tariff, load, tariff_ids

MONTHS_PER_SCHEME = 1200
"""Priced months for each tariff and scheme, a home without solar counting as one."""
METER_CASES = 300
HOMES_PER_RULE = 8
"""Each is one to three calendar months, so every rule is run for over 200 days."""

EPOCH = datetime(1970, 1, 1)

Case = dict[str, Any]


def plain(value: object) -> Any:
    """As JSON can hold it. A time of day is minutes from 1970, with no time zone."""
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, datetime):
        return int((value - EPOCH).total_seconds()) // 60
    if isinstance(value, date):
        return value.isoformat()
    if is_dataclass(value) and not isinstance(value, type):
        return {f.name: plain(getattr(value, f.name)) for f in fields(value)}
    if isinstance(value, tuple | list):
        return [plain(one) for one in value]
    return value


def outcome(work: Any) -> Any:
    """What the work gives, or the words with which it refuses."""
    try:
        return work()
    except ValueError as error:
        return {"refused": str(error)}


def billed(
    readings: Readings, home: Home, tariff: Tariff, bank: Bank, choices: Choices
) -> dict[str, Any]:
    found = bill(readings, home, tariff, bank, choices)
    shown = plain(found) | {"total": found.total}
    names = ("item", "plain", "about", "could_change_answer", "above_load_kw", "only", "highest")
    shown["missing"] = [{k: gap[k] for k in names} for gap in shown["missing"]]
    return {"bill": shown, "settled": plain(settle(found.bank, home, tariff, choices))}


LOADS = (1, 3000, 5000, 9999, 10_000, 10_001, 12_000, 15_000, 20_000, 20_001, 25_000, 30_000)
PLANTS = (999, 1000, 2000, 2001, 3000, 5000, 5001, 10_000, 10_001, 12_000, 20_000, 20_001, 25_000)
EDGES = (0, 50, 75, 100, 150, 200, 250, 300, 350, 400, 500)


def random_home(tariff_id: str, scheme: str | None, rng: random.Random) -> Home:
    usual = rng.random() < 0.75
    contract = rng.choice((5000, 12_000, 20_000) if usual else LOADS)
    plant = rng.choice((1000, 2000, 2001, 3000, 5000) if usual else PLANTS)
    return Home(
        phase="three_phase" if contract > 10_000 else rng.choice(("single_phase", "three_phase")),
        contract_w=contract,
        solar_w=min(plant, contract) if scheme and usual else plant if scheme else 0,
        scheme=scheme,
        prepaid=rng.random() < 0.5,
        urban=rng.random() < 0.5,
        on_time_of_day=rng.random() < (0.97 if tariff_id == "bihar-ds2" else 0.6),
        fixed_per_kw=rng.random() < 0.2,
        earlier_solar=rng.random() < 0.3,
    )


def random_month(tariff: Tariff, rng: random.Random) -> date:
    first, last = tariff.valid_from, tariff.valid_to
    count = (last.year - first.year) * 12 + last.month - first.month + 1
    if rng.random() < 0.15:
        return date(last.year, 3, 1)
    # Sometimes a month before or after the tariff, which is refused.
    at = first.year * 12 + first.month - 1 + rng.randrange(-1, count + 1)
    if rng.random() < 0.97:
        at = first.year * 12 + first.month - 1 + rng.randrange(count)
    return date(at // 12, at % 12 + 1, 1)


def amounts(count: int, top: int, rng: random.Random) -> list[int]:
    return [rng.randrange(top) if rng.random() < 0.8 else 0 for _ in range(count)]


def random_readings(tariff: Tariff, home: Home, month: date, rng: random.Random) -> Readings:
    bounds = day_bounds(tariff)
    parts = len(bounds) - 1
    # The largest is far past what any home uses: there a product passes 2^53.
    top = rng.choice((100, 5_000, 60_000, 150_000, 1_000_000))
    if rng.random() < 0.02:
        top = 10**14
    imported = amounts(parts, top, rng)
    exported = amounts(parts, top, rng) if home.scheme else [0] * parts
    if rng.random() < 0.25:
        # A whole month at a limit, or one watt-hour to either side of it.
        total = max(rng.choice(EDGES) * 1000 + rng.choice((-1, 0, 1)), 0)
        cuts = sorted(rng.randrange(total + 1) for _ in range(parts - 1))
        imported = [b - a for a, b in zip([0, *cuts], [*cuts, total], strict=True)]
        if rng.random() < 0.7:
            exported = [0] * parts
    peak = rng.choice((0, 2250, 3150, 3151, 4000, 4200, 4201, 5250, rng.randrange(40_000)))
    generated: int | None = sum(exported) + rng.randrange(top)
    if rng.random() < 0.05:
        generated = None
    return Readings(month, bounds, tuple(imported), tuple(exported), peak, generated)


def random_bank(home: Home, rng: random.Random) -> Bank:
    if not home.scheme or rng.random() < 0.3:
        return Bank()
    top = 10**14 if rng.random() < 0.02 else rng.choice((100, 90_000, 2_000_000))
    if home.scheme.endswith("net-billing"):
        return Bank(paise=rng.randrange(top))
    return Bank(wh=rng.randrange(top))


def month_cases() -> Iterator[Case]:
    rng = random.Random(20261225)  # noqa: S311
    for tariff_id in tariff_ids():
        tariff = load(tariff_id)
        for scheme in (None, *(s.id for s in tariff.solar)):
            priced = 0
            while priced < MONTHS_PER_SCHEME:
                home = random_home(tariff_id, scheme, rng)
                month = random_month(tariff, rng)
                readings = random_readings(tariff, home, month, rng)
                bank = random_bank(home, rng)
                given = {
                    "tariff": tariff_id,
                    "home": plain(home),
                    "readings": plain(readings),
                    "bank": plain(bank),
                }
                listed = outcome(lambda: ways(home, tariff, month))  # noqa: B023
                yield {"kind": "ways", **given, "expect": plain(listed)}
                if isinstance(listed, dict):
                    listed = ((home, Choices()),)
                for way, choices in listed:
                    found = outcome(lambda: billed(readings, way, tariff, bank, choices))  # noqa: B023
                    priced += "refused" not in found
                    yield {
                        "kind": "month",
                        **given,
                        "home": plain(way),
                        "choices": asdict(choices),
                        "expect": found,
                    }


def meter_cases() -> Iterator[Case]:
    rng = random.Random(7)  # noqa: S311
    for index in range(METER_CASES):
        tariff_id = rng.choice(tariff_ids())
        minutes = rng.choice((1, 5, 15, 30, 60) if index % 50 == 0 else (30, 60, 45, 90, 120))
        first = datetime(rng.choice((2026, 2027, 2028)), rng.randrange(1, 13), 1)
        days = monthrange(first.year, first.month)[1]
        top = 10**9 if rng.random() < 0.05 else 3000
        measured = rng.random() < 0.7
        steps = []
        for k in range(days * 24 * 60 // minutes):
            out = rng.randrange(top)
            made = out + rng.randrange(top) if measured else None
            at = first + timedelta(minutes=minutes * k)
            steps.append(Step(at, minutes, rng.randrange(top), out, made))
        found = outcome(lambda: plain(read_meter(steps, load(tariff_id))))  # noqa: B023
        yield {"kind": "meter", "tariff": tariff_id, "steps": plain(steps), "expect": found}


@dataclass
class Asks:
    """A controller that asks for amounts of its own: halves of a watt-hour, and too much."""

    asked: list[Action]
    at: int = 0

    def decide(self, view: View) -> Action:
        self.at += 1
        return self.asked[self.at - 1]


def random_year(
    name: str,
    first: datetime,
    rng: random.Random,
    months: int = 1,
    lengths: Sequence[int] = (60, 60, 30, 15),
) -> HomeYear:
    """Some whole months, one after another, in steps of one of these lengths."""
    minutes = rng.choice(lengths)
    per_hour = 60 // minutes
    ahead = [first.year * 12 + first.month - 1 + k for k in range(months)]
    count = sum(monthrange(at // 12, at % 12 + 1)[1] for at in ahead) * 24 * per_hour
    # Small homes too, so that months end near each number of units that a rule watches for.
    most = rng.choice((300, 600, 1000, 2500))
    load = tuple(rng.randrange(most // per_hour) for _ in range(count))
    sun = tuple(
        rng.randrange(900 // per_hour) if 6 <= (k // per_hour) % 24 < 18 else 0
        for k in range(count)
    )
    grid = [True] * count
    for _ in range(rng.choice((0, 0, 6))):
        start = rng.randrange(count)
        for k in range(start, min(start + rng.randrange(1, 8 * per_hour), count)):
            grid[k] = False
    cars, at = [], 0
    while True:
        arrive = at + rng.randrange(1, 30 * per_hour)
        leave = arrive + rng.randrange(1, 16 * per_hour)
        if leave > count:
            break
        cars.append(Session(arrive, leave, rng.randrange(0, 30_000)))
        at = leave
    return HomeYear(name, first, minutes, load, sun, tuple(cars), tuple(grid), ("everything",))


def settings(rule: Rule, index: int, rng: random.Random) -> Rule:
    """The rule with other settings. Over the homes, every value that it can have comes up."""
    if rule.name == "do nothing":
        return rule
    changes: dict[str, Any] = {
        "car_from": CAR_TIMES[index % len(CAR_TIMES)],
        "spread_car": index % 2 == 1,
        "draw_most_w": DRAWS[index // 2 % len(DRAWS)],
    }
    if rule.battery:
        changes["feeds_car"] = index % 3 != 0
        if rule.give != (0, 1440):
            changes["give"] = EVENINGS[index % len(EVENINGS)]
    if rule.fill:
        changes["fill"] = FILLS[index % len(FILLS)]
        changes["fill_to_percent"] = FILL_LEVELS[index % len(FILL_LEVELS)]
    if rule.units is not None:
        changes["units"] = rng.choice(UNITS)
        changes["net_units"] = index % 2 == 0
    return replace(rule, **changes)


def random_battery(rng: random.Random) -> Battery:
    capacity = rng.choice((1000, 5000, 9999, 13_500))
    return Battery(
        capacity,
        rng.choice((500, 2500, 5000)),
        keep_wh=rng.choice((0, 0, capacity // 5)),
        into=rng.choice((950, 900, 1000, 873)),
        out_of=rng.choice((950, 900, 1000, 911)),
    )


def scored(run: Run, home: Home, tariff: Tariff, wear: int, choices: Choices) -> dict[str, Any]:
    found = score(run, home, tariff, wear, choices)
    return {
        "bills": [b.total for b in found.bill.bills],
        "settlements": [line.paise for line in found.bill.settlements],
        "banks": [plain(b.bank) for b in found.bill.bills],
        "wear": found.wear_paise,
        "missed_car": found.missed_car_paise,
        "total": found.total,
    }


def simulated(run: Run) -> dict[str, Any]:
    return {
        "steps": plain(run.steps),
        "stored": list(run.stored),
        "unserved": list(run.unserved),
        "wasted": list(run.wasted),
        "corrections": run.corrections,
        "missed_car_wh": run.missed_car_wh,
        "discharged_wh": run.discharged_wh,
    }


def scheme_home(tariff_id: str, index: int) -> Home:
    """A home that can have a bill under every scheme of the tariff, one after the other."""
    schemes = (None, *(s.id for s in load(tariff_id).solar))
    scheme = schemes[1:][index % (len(schemes) - 1)]
    return Home("three_phase", 5000, 3000, scheme, on_time_of_day=True)


# Runs over more than one month: across 31 March, where the bank is settled, and across December.
# Only the Kerala tariff covers March 2026.
SPANS = {
    2: (datetime(2026, 12, 1), 2),
    5: (datetime(2027, 1, 1), 3),
    6: (datetime(2026, 3, 1), 2),
}


def run_cases() -> Iterator[Case]:
    rng = random.Random(8)  # noqa: S311
    for number, rule in enumerate((*RULES, None)):
        for index in range(HOMES_PER_RULE):
            tariff_id = tariff_ids()[(number + index) % len(tariff_ids())]
            if index == 6:
                tariff_id = "kerala-lt1"
            home = scheme_home(tariff_id, index)
            # Every third month is March, where the bank is settled.
            first = datetime(2027, 3, 1) if index % 3 == 0 else datetime(2026, 4 + index, 1)
            first, months = SPANS.get(index, (first, 1))
            made = random_year(f"{number}-{index}", first, rng, months)
            battery = random_battery(rng) if rule is None or rule.battery else NO_BATTERY
            solar_w = home.solar_w
            start = {"stored": 0, "taken": 0, "sent": 0}
            if index % 4 == 1:
                start = {
                    "stored": rng.randrange(battery.capacity_wh + 1),
                    "taken": rng.randrange(600_000),
                    "sent": rng.randrange(100_000),
                }
            controller: Rule | Asks
            if rule is None:
                asked = [
                    Action(
                        rng.choice((rng.randrange(-4000, 4000) + 0.5, rng.randrange(-9000, 9000))),
                        rng.choice((0, rng.randrange(-100, 5000) + 0.5, 10**6)),
                    )
                    for _ in made.load
                ]
                controller, shown = Asks(asked), {"asked": plain(asked)}
            else:
                controller = settings(rule, index, rng)
                shown = {"rule": plain(controller), "settings": controller.settings}
            run = simulate(made, battery, solar_w, controller, **start)
            tariff = load(tariff_id)
            wear = rng.choice((0, 40_000, 23_457))
            way, choices = ways(home, tariff, first.date())[-1]
            yield {
                "kind": "run",
                "tariff": tariff_id,
                "home": plain(way),
                "choices": asdict(choices),
                "made": plain(made),
                "battery": plain(battery),
                "solar_w": solar_w,
                "start": start,
                "wear": wear,
                **shown,
                "expect": simulated(run)
                | {"score": outcome(lambda: scored(run, way, tariff, wear, choices))},  # noqa: B023
            }


def tune_case() -> Iterator[Case]:
    """The settings of every rule, chosen on two made-up homes."""
    rng = random.Random(9)  # noqa: S311
    tariff, home = load("kerala-lt1"), scheme_home("kerala-lt1", 0)
    training = [random_year(name, datetime(2026, 6, 1), rng) for name in ("a", "b")]
    battery = Battery(5000, 2500)

    def cost(rule: Rule, one: HomeYear) -> int:
        run = simulate(one, battery if rule.battery else NO_BATTERY, home.solar_w, rule)
        return score(run, home, tariff, 40_000).total

    best = tune(training, cost)
    yield {
        "kind": "tune",
        "tariff": tariff.id,
        "home": plain(home),
        "training": plain(training),
        "battery": plain(battery),
        "wear": 40_000,
        "expect": [{"rule": plain(rule), "settings": rule.settings} for rule in best.values()],
    }


def main() -> None:
    for source in (month_cases(), meter_cases(), run_cases(), tune_case()):
        for case in source:
            sys.stdout.write(json.dumps(case, separators=(",", ":")) + "\n")


if __name__ == "__main__":
    main()
