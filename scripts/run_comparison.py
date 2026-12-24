"""Resumable planner-vs-rules comparison on MADE-UP homes. It says nothing about real homes.

For each tariff, scheme and wear rate, under every reading of the solar rules, this runs the
planner over a whole settlement year on the made-up evaluation homes and, beside it, the best
simple rule that was tuned and picked on the separate training homes. It writes one JSON record per
(tariff, scheme, wear, reading, home), so a run can stop when the measure lock is released and
resume later without redoing finished jobs. The planner solves a problem for every hour, so a
home-year takes many minutes; run this under the lock, in holds, releasing between.

    uv run python scripts/run_comparison.py --out FILE --minutes 40   # run a hold's worth
    uv run python scripts/run_comparison.py --out FILE --dry-run      # list jobs only
    uv run python scripts/run_comparison.py --check-split maharashtra-lt1b

The homes are simulated, so the figures are for building and checking the planner only, never a
claim about real homes. Keep the output file out of the repository.
"""

import argparse
import json
import time
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import FIRST_COMPLETED, Future, ProcessPoolExecutor, wait
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from batteryornot.bill import ways
from batteryornot.cli import CACHE
from batteryornot.compare import Comparison, Reading, compare, example_home, split
from batteryornot.home import NO_BATTERY, Battery, HomeYear, simulated_home, sun_year
from batteryornot.outlook import Setting
from batteryornot.planner import NODES, Forecast, Planner, SameAsYesterday
from batteryornot.sim import Run, score, simulate
from batteryornot.solar import read_power
from batteryornot.tariff import SCALE, load
from batteryornot.weather import SUN_FROM

BATTERY = Battery(5000, 2500)
START = date(2026, 4, 1)
WEARS: tuple[float, ...] = (4.0, 1.0)
"""Rupees a kWh of wear. Rs 4 is the main case and runs first; Rs 1 is the second."""

FORECASTS: dict[str, Callable[[], Forecast]] = {"naive": SameAsYesterday}
REFUSED = {
    "average": "it was built by mistake and is in no decision",
    "similar": "it waits for real homes",
    "known": "it sees the future, and that check was cancelled",
}
"""Every home in this script is made up, and only the first forecast is compared on those."""

ARMS: tuple[tuple[str, str | None], ...] = (
    ("kerala-lt1", "kerala-2025-net-metering"),
    ("kerala-lt1", "kerala-2025-net-billing"),
    ("bihar-ds2", "bihar-2018-same-zone"),
    ("maharashtra-lt1b", None),
)
"""(tariff, scheme). None takes the tariff's first scheme. These are the pre-registered arms."""


@dataclass(frozen=True)
class Job:
    forecast: str
    tariff: str
    scheme: str | None
    wear: float
    reading: int
    home: str

    @property
    def key(self) -> str:
        return (
            f"{self.forecast}|{self.tariff}|{self.scheme}|{self.wear:g}|{self.reading}|{self.home}"
        )


@dataclass(frozen=True)
class PlannerResult:
    """What one planner home-year produced. The cost is in paise."""

    cost: int
    missed_car_wh: int
    unserved_wh: int
    released: int
    failures: int
    unfinished: int

    def row(self) -> list[int]:
        return [self.cost, self.missed_car_wh, self.unserved_wh, *self.faults()]

    def faults(self) -> list[int]:
        return [self.released, self.failures, self.unfinished]


def homes_for(tariff_id: str, count: int) -> list[HomeYear]:
    """The simulated homes under this tariff's own sun and temperature, named 0, 1, 2, ..."""
    place, hours = read_power((CACHE / f"{tariff_id.split('-')[0]}.json").read_bytes())
    sun, air = sun_year(place, hours, SUN_FROM)
    return [simulated_home(str(i), START, sun, air) for i in range(count)]


def reading_count(tariff_id: str, scheme: str | None) -> int:
    tariff = load(tariff_id)
    return len(list(ways(example_home(tariff, scheme), tariff, START)))


def run_planner(job: tuple[str, Reading, float, HomeYear, str]) -> PlannerResult:
    """Carry out the planner over one home-year. Module level so a worker process can run it."""
    tariff_id, reading, wear, one, forecast = job
    tariff = load(tariff_id)
    planner = Planner(
        Setting(reading.home, tariff, BATTERY, wear, reading.choices),
        FORECASTS[forecast](),
    )
    run = simulate(one, BATTERY, reading.home.solar_w, planner)
    return PlannerResult(
        bill_cost(run, reading, tariff_id, wear),
        run.missed_car_wh,
        sum(run.unserved),
        planner.released,
        planner.failures,
        planner.unfinished,
    )


def bill_cost(run: Run, reading: Reading, tariff_id: str, wear: float) -> int:
    tariff = load(tariff_id)
    return score(run, reading.home, tariff, round(wear * SCALE), reading.choices).total


def best_rule_cost(reading: Reading, tariff_id: str, wear: float, one: HomeYear) -> int:
    """The cost on this one home of the rule that won on the training homes. Cheap: no solve."""
    rule = reading[reading.best].rule
    battery = BATTERY if rule.battery else NO_BATTERY
    run = simulate(one, battery, reading.home.solar_w, rule)
    return bill_cost(run, reading, tariff_id, wear)


def arm_setup(
    tariff_id: str, scheme: str | None, wear: float, homes: Sequence[HomeYear]
) -> tuple[Comparison, list[HomeYear]]:
    """The readings with their tuned rules, and the made-up evaluation homes, for one arm
    and wear.
    """
    tariff = load(tariff_id)
    home = example_home(tariff, scheme)
    comparison = compare(list(homes), home, BATTERY, tariff, round(wear * SCALE))
    _, evaluation = split(list(homes))
    return comparison, evaluation


def all_jobs(homes_count: int, forecast: str, wears: Sequence[float]) -> Iterator[Job]:
    """Every job for one forecast and the given wears, in a stable order. The reading index comes
    from `ways()`.
    """
    for tariff_id, scheme in ARMS:
        homes = homes_for(tariff_id, homes_count)
        _, evaluation = split(homes)
        count = reading_count(tariff_id, scheme)
        for wear in wears:
            for reading in range(count):
                for one in evaluation:
                    yield Job(forecast, tariff_id, scheme, wear, reading, one.id)


def done_keys(out: Path) -> set[str]:
    if not out.exists():
        return set()
    keys = set()
    for raw in out.read_text().splitlines():
        line = raw.strip()
        if line and not line.startswith("#"):
            keys.add(str(json.loads(line)["key"]))
    return keys


def write_record(out: Path, record: dict[str, object]) -> None:
    with out.open("a") as handle:
        handle.write(json.dumps(record, sort_keys=True) + "\n")


def run(
    out: Path,
    homes_count: int,
    workers: int,
    minutes: float,
    dry_run: bool,
    forecast: str,
    wears: Sequence[float],
) -> None:
    done = done_keys(out)
    todo = [job for job in all_jobs(homes_count, forecast, wears) if job.key not in done]
    print(f"{len(done)} done, {len(todo)} to do, out of {len(done) + len(todo)} jobs.")
    if dry_run:
        for job in todo:
            print("  TODO", job.key)
        return
    if not todo:
        print("Nothing to do.")
        return

    deadline = time.monotonic() + minutes * 60
    by_arm: dict[tuple[str, str | None, float], list[Job]] = {}
    for job in todo:
        by_arm.setdefault((job.tariff, job.scheme, job.wear), []).append(job)

    launched = 0
    for (tariff_id, scheme, wear), jobs in by_arm.items():
        if time.monotonic() >= deadline:
            break
        homes = homes_for(tariff_id, homes_count)
        comparison, evaluation = arm_setup(tariff_id, scheme, wear, homes)
        evaluation_by_id = {one.id: one for one in evaluation}
        started = time.monotonic()
        queue = list(jobs)
        at = 0
        pending: dict[Future[PlannerResult], Job] = {}
        with ProcessPoolExecutor(workers) as pool:
            while True:
                # Keep at most `workers` jobs in flight; launch no new one past the deadline.
                while len(pending) < workers and at < len(queue) and time.monotonic() < deadline:
                    job = queue[at]
                    at += 1
                    reading = comparison.readings[job.reading]
                    one = evaluation_by_id[job.home]
                    task = (tariff_id, reading, wear, one, job.forecast)
                    pending[pool.submit(run_planner, task)] = job
                    launched += 1
                if not pending:
                    break
                finished, _ = wait(pending, return_when=FIRST_COMPLETED)
                for future in finished:
                    job = pending.pop(future)
                    reading = comparison.readings[job.reading]
                    one = evaluation_by_id[job.home]
                    result = future.result()
                    best = best_rule_cost(reading, tariff_id, wear, one)
                    write_record(
                        out,
                        {
                            "key": job.key,
                            "forecast": job.forecast,
                            "tariff": tariff_id,
                            "scheme": scheme,
                            "wear": wear,
                            "reading": job.reading,
                            "home": job.home,
                            "best_rule": reading.best,
                            "without_battery_rule": reading.without,
                            "choices": str(reading.choices),
                            "scheme_billed": reading.home.scheme,
                            "planner_paise": result.cost,
                            "best_rule_paise": best,
                            "missed_car_wh": result.missed_car_wh,
                            "unserved_wh": result.unserved_wh,
                            "released": result.released,
                            "failures": result.failures,
                            "unfinished": result.unfinished,
                        },
                    )
                    elapsed = time.monotonic() - started
                    print(f"  saved {job.key}  ({elapsed / 60:.1f} min into this arm)", flush=True)
    print(f"Launched {launched} jobs this hold.")


def check_split(tariff_id: str, homes_count: int, workers: int, forecast: str) -> None:
    """A split run must equal a whole one: run an arm's planner jobs all at once, then one at a
    time, and require every field to match. Uses the first wear and the arm's scheme.
    """
    scheme = next((s for t, s in ARMS if t == tariff_id), None)
    wear = WEARS[0]
    homes = homes_for(tariff_id, homes_count)
    comparison, evaluation = arm_setup(tariff_id, scheme, wear, homes)
    jobs = [
        (tariff_id, comparison.readings[r], wear, one, forecast)
        for r in range(len(comparison.readings))
        for one in evaluation
    ]
    if len(jobs) < 2:
        raise SystemExit(f"{tariff_id} has only {len(jobs)} job(s); need two to split")
    with ProcessPoolExecutor(workers) as pool:
        whole = list(pool.map(run_planner, jobs))
    apart: list[PlannerResult] = []
    for job in jobs:
        with ProcessPoolExecutor(1) as pool:
            apart.extend(pool.map(run_planner, [job]))
    same = whole == apart
    for (_t, reading, _w, one, _f), a, b in zip(jobs, whole, apart, strict=True):
        mark = "ok  " if a == b else "DIFF"
        print(f"  {mark} billed {reading.home.scheme} home {one.id}: {a.row()} vs {b.row()}")
    print("SPLIT EQUALS WHOLE" if same else "SPLIT DIFFERS FROM WHOLE")
    if not same:
        raise SystemExit(1)


def main() -> None:
    options = argparse.ArgumentParser(description=__doc__)
    options.add_argument("--out", type=Path, default=Path("comparison-results.ndjson"))
    options.add_argument("--homes", type=int, default=4)
    options.add_argument("--workers", type=int, default=2)
    options.add_argument("--minutes", type=float, default=40.0)
    options.add_argument("--dry-run", action="store_true")
    options.add_argument("--check-split", metavar="TARIFF")
    options.add_argument("--forecast", choices=[*FORECASTS, *REFUSED], default="naive")
    options.add_argument(
        "--wears", type=float, nargs="*", default=list(WEARS), help="Wear rates to run."
    )
    asked = options.parse_args()
    if asked.forecast in REFUSED:
        options.error(
            f"{asked.forecast} is not run on made-up homes: {REFUSED[asked.forecast]}. "
            "See docs/comparison.md."
        )
    print(
        f"NODES={NODES}, forecast={asked.forecast}. "
        "SIMULATED homes; nothing here is a claim about real homes."
    )
    if asked.check_split:
        check_split(asked.check_split, asked.homes, asked.workers, asked.forecast)
    else:
        run(
            asked.out,
            asked.homes,
            asked.workers,
            asked.minutes,
            asked.dry_run,
            asked.forecast,
            asked.wears,
        )


if __name__ == "__main__":
    main()
