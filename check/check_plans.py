"""Do runs and plans stay at or above the bound on made-up homes? Prints counts and times, no cost.

    check_plans.py year   SHARE OF     every run under every reading, and the planner under one of
                                       them, against the bound of the whole year
    check_plans.py month  SHARE OF     every run, and the planner with each of its forecasts, over
                                       one or two months under one reading

The homes are those of `check_bound.py`: 45 with an ordinary battery and 36 with a random one.
"""

import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import highspy

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "check"), str(ROOT / "scripts"), str(ROOT / "src")]

from check_bound import HOMES, made_up  # noqa: E402

from batteryornot import solver as solver_module  # noqa: E402
from batteryornot.bill import ways  # noqa: E402
from batteryornot.bound import lower_bound  # noqa: E402
from batteryornot.forecast import SimilarDays  # noqa: E402
from batteryornot.outlook import Setting  # noqa: E402
from batteryornot.planner import Known, Planner, SameAsYesterday  # noqa: E402
from batteryornot.sim import score, simulate  # noqa: E402
from batteryornot.tariff import SCALE, load  # noqa: E402
from batteryornot.yearly import RUNS  # noqa: E402

LONGEST = 420.0
"""Seconds for the bound of one year. What the solver has proven by then is a bound as well."""


class Timed(highspy.Highs):
    seconds = highspy.kHighsInf

    def __init__(self):
        super().__init__()
        self.setOptionValue("time_limit", Timed.seconds)


solver_module.highspy.Highs = Timed


def bound_of(made, setting, longest):
    """A cost that nothing can be below, and how far the solver got with it."""
    Timed.seconds = longest
    try:
        found = lower_bound(made, setting)
        return found.rupees, "finished" if found.complete else "stopped"
    except solver_module.NoPlan:
        pass
    finally:
        Timed.seconds = highspy.kHighsInf
    # It found no plan in that time. Without its switches the problem is easy, and no dearer.
    real = solver_module.Problem.solve

    def relaxed(self, **_):
        self.whole = [False] * len(self.whole)
        return real(self)

    solver_module.Problem.solve = relaxed
    try:
        return lower_bound(made, setting).rupees, "relaxed"
    finally:
        solver_module.Problem.solve = real


def check(index, months):
    tariff_id, home, battery, made = made_up(index, months)
    tariff, rate = load(tariff_id), (0.0, 1.0, 4.0)[index // 3 % 3]
    readings = ways(home, tariff, made.start.date())
    chosen = index % len(readings)
    names = "readings", "runs", "plans", "failures", "finished", "stopped", "relaxed"
    counts, broken, took = dict.fromkeys(names, 0), [], [0.0, 0.0, 0.0]

    def timed(which, work, *given):
        at = time.monotonic()
        found = work(*given)
        took[which] += time.monotonic() - at
        return found

    rules = [rule for rule in RUNS if home.scheme or not rule.export]
    runs = timed(
        1, lambda: [(rule.name, simulate(made, battery, home.solar_w, rule)) for rule in rules]
    )
    for number, (way, choices) in enumerate(readings):
        if months < 12 and number != chosen:
            continue
        setting = Setting(way, tariff, battery, rate, choices)
        longest = LONGEST if months == 12 else highspy.kHighsInf
        least, how = timed(0, bound_of, made, setting, longest)
        counts["readings"] += 1
        counts[how] += 1
        tried = list(runs)
        counts["runs"] += len(runs)
        if number == chosen:
            forecasts = [Known(made, way.solar_w)]
            if months < 12:
                forecasts += [SameAsYesterday(), SimilarDays()]
            for forecast in forecasts:
                planner = Planner(setting, forecast)
                run = timed(2, simulate, made, battery, way.solar_w, planner)
                counts["plans"] += 1
                counts["failures"] += planner.failures
                tried.append((f"planner {type(forecast).__name__}", run))
        for name, run in tried:
            found = score(run, way, tariff, round(rate * SCALE), choices)
            if found.total / 100 < least:
                broken.append((index, number, name))
    return index, made.minutes, counts, broken, took


def main():
    kind, share, of = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
    listed = [index for index in range(HOMES) if index % of == share]
    months = {index: 12 if kind == "year" else 1 + (index % 5 == 0) for index in listed}
    # The long ones begin at once: half-hour steps take longest.
    listed.sort(key=lambda index: (index if index < 45 else index - 45) % 5 != 4)
    total, broken, homes = {}, [], 0
    with ProcessPoolExecutor(os.cpu_count()) as pool:
        jobs = [pool.submit(check, index, months[index]) for index in listed]
        for job in as_completed(jobs):
            index, minutes, counts, wrong, took = job.result()
            homes += 1
            broken += wrong
            total = {name: total.get(name, 0) + count for name, count in counts.items()}
            held = f"BELOW {wrong}" if wrong else "all hold"
            print(
                f"home {index}, steps of {minutes} minutes: {counts}, {held}. Seconds for bound, "
                f"runs, plans: {[round(seconds) for seconds in took]}",
                flush=True,
            )
    print(f"{kind}: {homes} of {len(listed)} homes")
    print("compared:", total)
    print("below the bound (home, reading, run):", broken or "none")
    sys.exit(bool(broken) or homes < len(listed))


if __name__ == "__main__":
    main()
