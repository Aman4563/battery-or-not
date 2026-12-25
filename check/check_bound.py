"""Does the bound hold for made-up homes? Prints counts, and never what a home would pay.

    check_bound.py year   SHARE OF     every run of a year against the bound of that year
    check_bound.py month  SHARE OF     every run, the planner with two forecasts, and controllers
                                       that ask at random, against the bound of one or two months
"""

import os
import random
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "src")]

from engine_cases import outcome, random_battery, random_home, random_year  # noqa: E402
from yearly_cases import SCHEMES  # noqa: E402

from batteryornot.bill import ways  # noqa: E402
from batteryornot.bound import lower_bound  # noqa: E402
from batteryornot.home import Battery  # noqa: E402
from batteryornot.outlook import Setting  # noqa: E402
from batteryornot.planner import Known, Planner, SameAsYesterday  # noqa: E402
from batteryornot.sim import Action, score, simulate  # noqa: E402
from batteryornot.tariff import SCALE, load  # noqa: E402
from batteryornot.yearly import RUNS  # noqa: E402

ORDINARY = (Battery(5000, 2500), Battery(6080, 3200), Battery(3000, 1500), Battery(10_000, 5000))
HOMES = 81
SECONDS = 35 * 60
BEGAN = time.time()


class Asks:
    """Fills to the brim and empties again, at random, and never sells without a scheme."""

    def __init__(self, seed, may_sell):
        self.rng, self.may_sell = random.Random(seed), may_sell

    def decide(self, view):
        car = self.rng.choice((0, view.car.most_wh)) if view.car else 0
        least = -(10**6) if self.may_sell else -max(view.load_wh + car - view.solar_wh, 0)
        asked = self.rng.choice((-(10**6), 0, 10**6, 10**6, view.charge_most_wh))
        return Action(max(asked, least), car)


def made_up(index, months):
    """The 81 homes of the measurement: 45 with an ordinary battery, 36 with a random one."""
    ordinary = index < 45
    number = index if ordinary else index - 45
    rng = random.Random(f"fill {number}")
    tariff_id, scheme = SCHEMES[number % len(SCHEMES)]
    # Two months begin in February at the latest, since the tariffs end with March 2027.
    after = 0 if months == 12 else min(number % 12, 12 - months)
    first = datetime(2026 + (after > 8), (after + 3) % 12 + 1, 1)
    while True:
        home = random_home(tariff_id, scheme, rng)
        if isinstance(outcome(lambda: ways(home, load(tariff_id), first.date())), tuple):
            break
    if months == 12:
        lengths = (30,) if number % 5 == 4 else (60,)
    else:
        lengths = ((60,), (60,), (30,))[number % 3]
    made = random_year(f"{number}", first, rng, months, lengths)
    battery = ORDINARY[number % 4] if ordinary else random_battery(rng)
    return tariff_id, home, battery, made


def check(index, months, began):
    if time.time() - began > SECONDS:
        return None
    at = time.monotonic()
    tariff_id, home, battery, made = made_up(index, months)
    tariff = load(tariff_id)
    wear = (0.0, 1.0, 4.0)[index // 3 % 3]
    counts = {"readings": 0, "runs": 0, "full": 0, "planner": 0, "at random": 0, "stopped": 0}
    broken = []
    rules = [rule for rule in RUNS if home.scheme or not rule.export]
    runs = [(rule.name, simulate(made, battery, home.solar_w, rule)) for rule in rules]
    counts["full"] = sum(battery.capacity_wh in run.stored for _, run in runs)
    wild = [
        (f"at random {n}", simulate(made, battery, home.solar_w, Asks(n, bool(home.scheme))))
        for n in range(20)
    ]
    for number, (way, choices) in enumerate(ways(home, tariff, made.start.date())):
        setting = Setting(way, tariff, battery, wear, choices)
        bound = lower_bound(made, setting)
        counts["stopped"] += not bound.complete
        counts["readings"] += 1
        tried = [(name, "runs", run) for name, run in runs]
        tried += [(name, "at random", run) for name, run in wild]
        if months < 12 and number < 2:
            for forecast in (Known(made, way.solar_w), SameAsYesterday()):
                planner = Planner(setting, forecast)
                run = simulate(made, battery, way.solar_w, planner)
                tried.append((f"planner {type(forecast).__name__}", "planner", run))
        for name, kind, run in tried:
            found = score(run, way, tariff, round(wear * SCALE), choices)
            counts[kind] += 1
            if found.total / 100 < bound.rupees:
                broken.append((index, number, name))
    return counts, broken, time.monotonic() - at


def main():
    kind, share, of = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
    listed = [index for index in range(HOMES) if index % of == share]
    total, broken, homes, longest = {}, [], 0, 0.0
    with ProcessPoolExecutor(os.cpu_count()) as pool:
        jobs = [
            pool.submit(check, index, 12 if kind == "year" else 1 + (index % 5 == 0), BEGAN)
            for index in listed
        ]
        for job in as_completed(jobs):
            found = job.result()
            if found is None:
                continue
            counts, wrong, took = found
            homes, longest = homes + 1, max(longest, took)
            broken += wrong
            total = {name: total.get(name, 0) + count for name, count in counts.items()}
            print(f"{homes} homes, {total['readings']} readings", flush=True)
    print(f"{kind}: {homes} of {len(listed)} homes, the longest took {longest:.0f} s")
    print("compared:", total)
    print("below the bound (home, reading, run):", broken or "none")
    sys.exit(bool(broken) or homes < len(listed))


if __name__ == "__main__":
    main()
