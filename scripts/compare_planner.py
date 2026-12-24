"""Compare the planner with the tuned rules on MADE-UP homes, under every reading of the rules.

Run by hand, after `batteryornot weather`. It checks the planner. It says nothing about real homes.
It covers one settlement year from April, because units still banked at the end count for nothing.
The planner solves a problem for every hour, so one tariff can take hours.
"""

import argparse
from collections.abc import Iterator
from concurrent.futures import ProcessPoolExecutor
from datetime import date

from batteryornot.cli import CACHE
from batteryornot.compare import Reading, caveats, compare, example_home, split
from batteryornot.home import NO_BATTERY, Battery, HomeYear, simulated_home, sun_year
from batteryornot.outlook import Setting
from batteryornot.planner import Planner, SameAsYesterday
from batteryornot.rules import Rule
from batteryornot.sim import Run, score, simulate
from batteryornot.solar import read_power
from batteryornot.tariff import SCALE, load
from batteryornot.weather import SUN_FROM

BATTERY = Battery(5000, 2500)
Result = tuple[int, int, int, int, int, int]
"""Cost in paise, missed car energy, unserved use, steps out of the month's plan, steps with
no plan, and unfinished solves.
"""


def run_planner(job: tuple[str, Reading, float, HomeYear]) -> Result:
    tariff_id, reading, wear, one = job
    tariff = load(tariff_id)
    planner = Planner(
        Setting(reading.home, tariff, BATTERY, wear, reading.choices), SameAsYesterday()
    )
    run = simulate(one, BATTERY, reading.home.solar_w, planner)
    return (
        cost(run, reading, tariff_id, wear),
        run.missed_car_wh,
        sum(run.unserved),
        planner.released,
        planner.failures,
        planner.unfinished,
    )


def cost(run: Run, reading: Reading, tariff_id: str, wear: float) -> int:
    tariff = load(tariff_id)
    return score(run, reading.home, tariff, round(wear * SCALE), reading.choices).total


def rule_costs(tariff_id: str, reading: Reading, wear: float, homes: list[HomeYear]) -> list[int]:
    rule: Rule = reading[reading.best].rule
    battery = BATTERY if rule.battery else NO_BATTERY
    runs = [simulate(one, battery, reading.home.solar_w, rule) for one in homes]
    return [cost(run, reading, tariff_id, wear) for run in runs]


def rupees(paise: list[int]) -> str:
    each = ", ".join(f"{p / 100:,.0f}" for p in paise)
    return f"{sum(paise) / len(paise) / 100:>10,.0f}  ({each})"


def report(
    tariff_id: str, reading: Reading, wear: float, homes: list[HomeYear], results: list[Result]
) -> Iterator[str]:
    best = rule_costs(tariff_id, reading, wear, homes)
    planned = [result[0] for result in results]
    yield f"\n{tariff_id}, wear Rs {wear:g}, {reading.home.scheme}\n  {reading.choices}"
    for one in reading.rules:
        yield f"  {one.rule.name:34} {rupees([one.paise])}  {one.rule.settings}"
    yield f"  {'picked on the tuning homes':34} {rupees(best)}  {reading.best}"
    yield f"  {'planner':34} {rupees(planned)}"
    pairs = list(zip(planned, best, strict=True))
    ahead = sum(p < b for p, b in pairs)
    gain = sum(b - p for p, b in pairs) / len(pairs) / 100
    yield f"  {'THE PLANNER WINS' if gain > 0 else 'A SIMPLE RULE WINS'} by Rs {abs(gain):,.0f}"
    yield f"  the planner is cheaper in {ahead} of {len(pairs)} homes"
    missed, dark, released, failures, unfinished = (sum(r[i] for r in results) for i in range(1, 6))
    yield f"  missed car energy {missed} Wh, unserved use {dark} Wh"
    yield f"  steps out of the month's plan: {released}, with no plan: {failures}"
    yield f"  solves that stopped early: {unfinished}"


def main() -> None:
    options = argparse.ArgumentParser(description=__doc__)
    options.add_argument("tariff")
    options.add_argument("--scheme")
    options.add_argument("--homes", type=int, default=4)
    options.add_argument("--wear", type=float, default=4.0)
    options.add_argument("--workers", type=int, default=2)
    options.add_argument("--readings", type=int, nargs="*", help="Plan for these only, from 0.")
    asked = options.parse_args()
    tariff = load(asked.tariff)
    place, hours = read_power((CACHE / f"{asked.tariff.split('-')[0]}.json").read_bytes())
    sun, air = sun_year(place, hours, SUN_FROM)
    made_up = [simulated_home(f"{i}", date(2026, 4, 1), sun, air) for i in range(asked.homes)]
    home = example_home(tariff, asked.scheme)
    print("SIMULATED homes. Average rupees a year: bills, battery wear and missed car energy.")
    rate = round(asked.wear * SCALE)
    for caveat in caveats(home, BATTERY, tariff, 60, rate):
        print(f"- {caveat}")
    result = compare(made_up, home, BATTERY, tariff, round(asked.wear * SCALE))
    _, others = split(made_up)
    with ProcessPoolExecutor(asked.workers) as pool:
        for number, reading in enumerate(result.readings):
            if asked.readings is not None and number not in asked.readings:
                continue
            jobs = [(asked.tariff, reading, asked.wear, one) for one in others]
            results = list(pool.map(run_planner, jobs))
            print(*report(asked.tariff, reading, asked.wear, others, results), sep="\n", flush=True)


if __name__ == "__main__":
    main()
