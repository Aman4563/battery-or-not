"""Make random inputs to `answer()` and what Python says about each, for TypeScript to match.

One case a line, as JSON, to a pipe. Every amount and offer is made up, and nothing here is kept or
shown. A case only ever tells "equal" or "different".

Run by `web/test/answers.test.ts`.
"""

import json
import os
import random
import sys
from collections.abc import Iterator
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, replace
from typing import Any

from engine_cases import Case, outcome

from batteryornot.answer import (
    OFFER_YEARS,
    Answer,
    Contract,
    Option,
    Range,
    Results,
    answer,
    yearly_cost,
)
from batteryornot.offers import FILE, read_offers
from batteryornot.tariff import Highest, Missing, load, tariff_ids

ANSWERS = 5000
CHUNKS = 20
COSTS = 20_000
OFFERS = 2000

FOUND = read_offers(FILE.read_text("utf-8"))
OPTIONS = ("do nothing", "charge the car later", "charge the car evenly", "hold the draw")


def shown(found: Answer) -> Case:
    margin = found.margin and [found.margin.numerator, found.margin.denominator]
    return asdict(found) | {"margin": margin}


def two(rng: random.Random, low: int, high: int) -> tuple[int, int]:
    """The ends of a range, which are sometimes the same."""
    ends = (rng.randint(low, high), rng.randint(low, high))
    return (ends[0], ends[0]) if rng.random() < 0.2 else (min(ends), max(ends))


def random_span(rng: random.Random, capacity_wh: int) -> Range:
    real = FOUND.range()
    kind = rng.random()
    if kind < 0.35:
        return real
    if kind < 0.55 and capacity_wh >= 1000:
        price = rng.randint(2000, 40_000) * capacity_wh // 1000 + 1
        years = rng.randint(1, OFFER_YEARS)
        cycles = rng.choice((None, None, rng.randint(500, 8000)))
        size = f"{capacity_wh // 1000}.{capacity_wh % 1000:03}"
        interest = rng.choice((real.interest, (0, 0), two(rng, 0, 1500)))
        return replace(real, interest=interest).offer(price, size, years, cycles)
    price_ends = two(rng, 0, rng.choice((100, 3_000_000, 20_000_000)))
    if rng.random() < 0.15:
        price_ends = (0, rng.choice((0, price_ends[1])))
    return Range(
        price_ends,
        two(rng, 1, rng.choice((3, 15, 25))),
        two(rng, 1, rng.choice((100, 6000, 12_000))),
        two(rng, 0, rng.choice((1, 900, 2500))),
        longest_assumed=rng.random() < 0.5,
    )


def random_gaps(rng: random.Random) -> tuple[Missing, ...]:
    """Gaps of the real files, with the highest surcharge as it stands, changed or left out."""
    gaps = [gap for i in tariff_ids() for gap in load(i).missing]
    fuel = [gap for gap in gaps if gap.highest]
    rest = [gap for gap in gaps if not gap.highest]
    found = rng.sample(rest, rng.choice((0, 0, 1, 2)))
    if rng.random() < 0.75:
        item = rng.choice(fuel)
        if rng.random() < 0.4 and item.highest:
            rate = f"{rng.randrange(1, 100_000) / 10_000:.4f}"
            duty = rng.choice((None, "0", "0.1234"))
            cite = [cite.model_dump() for cite in item.highest.cite]
            most = Highest.model_validate({"rate": rate, "duty": duty, "when": "x", "cite": cite})
            item = item.model_copy(update={"highest": most})
        found.insert(rng.randrange(len(found) + 1), item)
    return tuple(found)


def random_contracts(rng: random.Random, count: int) -> list[Contract | None]:
    """A bigger contract for every reading, or for none. What it saves is often the same for all."""
    if rng.random() < 0.7:
        return [None] * count
    own, taken = rng.choice((2000, 2500, 3000, 1)), rng.choice((3000, 4000, 13_000))
    before, saved = rng.randrange(10**8), rng.randrange(1, 10**6)
    found: list[Contract | None] = []
    for _ in range(count):
        more = rng.choice((0, 0, rng.randrange(-200, 10**6)))
        now = before + more
        peak, after = rng.randrange(own, taken * 2), now - saved - rng.choice((0, 0, more))
        found.append(Contract(own, taken, peak, now, after, rng.random() < 0.5))
    return found


def random_results(rng: random.Random, span: Range, capacity_wh: int) -> list[Results]:
    base = rng.randrange(1_000_000, 20_000_000)
    names = OPTIONS[: rng.randint(2, len(OPTIONS))]
    spread = rng.choice((0, 0, 40_000, 200_000))
    units = rng.choice((0, 50_000, 1_000_000, 4_000_000))
    gaps = random_gaps(rng)
    count = rng.choice((1, 1, 1, 2, 2, 3, 4, 6))
    kindest = span.price[0], span.years[1], span.cycles[1], span.interest[0]
    hardest = span.price[1], span.years[0], span.cycles[0], span.interest[1]

    def cost(point: tuple[int, int, int, int], given: int) -> int:
        price, years, cycles, rate = point
        return yearly_cost(price, capacity_wh, years, cycles, rate, given)

    aim = rng.choices(("no", "yes", "between", "any"), (40, 30, 4, 26))[0]
    near = rng.choice((-1000, -1, 0, 0, 1, 1000))
    middle = rng.uniform(0.5 * cost(kindest, 0), 1.3 * cost(hardest, 0))
    rules = rng.choice((None, None, "the old rules"))
    schemes = [rng.choice(("a", "b")) if rng.random() < 0.3 else "a" for _ in range(count)]
    note = rng.choice((None, None, "Not worked out: another way to sell."))
    disputed = rng.random() < 0.3
    cuts, contracts = rng.random() < 0.3, random_contracts(rng, count)
    found = []
    for n in range(count):
        without = {
            name: Option(base - (rng.randint(0, spread) if name != OPTIONS[0] else 0), 0)
            for name in names
        }
        without = {
            name: Option(option.cost, 5_000_000 + rng.randint(-units, units) // 5)
            for name, option in without.items()
        }
        if aim == "between":
            # One option is cheaper without a surcharge and the other one at the highest. A battery
            # may then pay in between and at neither end.
            most = next((gap.highest for gap in gaps if gap.highest), None)
            less = rng.randint(1_000, 100_000)
            more_wh = 2 * less * 100_000 // max(1, most.with_duty if most else 1)
            without = dict.fromkeys(names, Option(base, 5_000_000))
            without[names[1]] = Option(base - less, 5_000_000 + more_wh)
            units = 0
        least = min(option.cost for option in without.values())
        kinder = middle * rng.choice((1, 1, rng.uniform(0.2, 1.2)))
        runs = []
        for _ in range(rng.choice((1, 2, 3, 8, 40))):
            given = rng.choice((0, 1, capacity_wh * rng.randint(1, 700), rng.randrange(10**7)))
            saves = int(kinder * rng.uniform(0.3, 1.05))
            if aim in ("no", "between"):
                saves = min(saves, cost(kindest, given) + near)
            elif aim == "yes":
                saves = max(saves, cost(hardest, given) + near)
            elif rng.random() < 0.3:
                # Exactly what it costs at some point of the ranges, or close to it.
                price, years, cycles, rate = (
                    rng.choice((*axis, rng.randint(*axis))) for axis in span.axes()
                )
                saves = cost((price, years, cycles, rate), given) + near
            billed = 5_000_000 + rng.randint(-units, units)
            if aim == "between":
                billed = (without[names[0]].billed_wh + without[names[1]].billed_wh) // 2
                saves = cost(kindest, given) - rng.randint(1, 50)
            runs.append(Option(least - saves, billed, given))
        found.append(
            Results(
                f"reading {n}",
                without,
                tuple(runs),
                gaps,
                schemes[n],
                disputed,
                rules if rng.random() < 0.7 else None,
                note,
                cuts,
                contracts[n],
            )
        )
    return found


def results_json(one: Results) -> Case:
    gaps = [gap.model_dump(mode="json") for gap in one.missing]
    names = ("reading", "scheme", "disputed", "rules", "left_out", "cuts")
    return {name: getattr(one, name) for name in names} | {
        "contract": one.contract and asdict(one.contract),
        "without": {name: asdict(option) for name, option in one.without.items()},
        "battery": [asdict(run) for run in one.battery],
        "missing": gaps,
    }


def answer_chunk(seed: int) -> list[str]:
    rng = random.Random(seed)  # noqa: S311
    lines = []
    for _ in range(ANSWERS // CHUNKS):
        capacity = rng.choice((5120, 5000, 2560, 10_240, 1, 999, 8000, rng.randint(1000, 20_000)))
        span = random_span(rng, capacity)
        results = random_results(rng, span, capacity)
        if rng.random() < 0.02:
            capacity = rng.choice((0, capacity + 1))
        if rng.random() < 0.02:
            results[-1] = rng.choice(
                (
                    replace(results[-1], battery=()),
                    replace(results[-1], without={"do nothing": Option(1, 1)}),
                    replace(results[-1], missing=()),
                    replace(results[-1], cuts=not results[-1].cuts),
                    replace(results[-1], contract=Contract(4000, 5000, 4201, 2, 1, False)),
                )
            )
        simulated = rng.choice(((), (), ("household use",), ("household use", "car sessions")))
        found = outcome(lambda: shown(answer(results, span, capacity, simulated=simulated)))  # noqa: B023
        case = {
            "kind": "answer",
            "results": [results_json(one) for one in results],
            "span": asdict(span),
            "capacity_wh": capacity,
            "simulated": simulated,
            "expect": found,
        }
        lines.append(json.dumps(case, separators=(",", ":")))
    return lines


def cost_cases() -> Iterator[Case]:
    """The battery's yearly cost: random inputs, and true costs of exactly half a paisa."""
    rng = random.Random(1)  # noqa: S311
    rows = []
    for _ in range(COSTS):
        point = [
            rng.randrange(rng.choice((10, 10_000, 5_000_000, 20_000_000))),
            rng.choice((1, 1000, 2560, 5120, 10_240, rng.randrange(1, 100_000))),
            rng.randint(1, 25),
            rng.randint(1, 10_000),
            rng.choice((0, 1, 865, rng.randrange(10_000))),
            rng.choice((0, 1, rng.randrange(1, 10**7))),
        ]
        rows.append(point)
    for rate in (0, 100, 500, 1000, 2000, 5000):
        # Over one year the cost is price x (1 + interest), so the half is exact.
        halves = [p for p in range(1, 200_000) if p * (10_000 + rate) % 10_000 == 5000]
        rows += [[p, 1000, 1, 10_000, rate, 0] for p in halves[:300]]
        rows += [[p, 500, 1, 10_000, rate, 0] for p in range(1, 400, 2)]
    for start in range(0, len(rows), 1000):
        part = rows[start : start + 1000]
        yield {"kind": "costs", "asked": part, "expect": [yearly_cost(*row) for row in part]}  # type: ignore[arg-type]


def offer_cases() -> Iterator[Case]:
    """What a visitor may type, right and wrong."""
    rng = random.Random(2)  # noqa: S311
    span = FOUND.range()
    for _ in range(OFFERS):
        rupees = rng.choice((rng.randrange(1000, 2_000_000), rng.randrange(1000, 200_000), 1000.5))
        kwh = rng.choice(
            ("5.12", "5", "0", "", "5,12", "five", "-5", "0.0001", f"{rng.uniform(0.5, 20):.3f}")
        )
        years = rng.choice((rng.randint(0, 27), rng.randint(1, 25), 5.5))
        cycles = rng.choice((None, None, rng.randint(0, 9000)))
        found = outcome(lambda: asdict(span.offer(rupees, kwh, years, cycles)))  # type: ignore[arg-type]  # noqa: B023
        yield {"kind": "offer", "asked": [rupees, kwh, years, cycles], "expect": found}


def file_cases() -> Iterator[Case]:
    """The range from the real file, and from files with other prices, warranties and cycles."""
    rng = random.Random(3)  # noqa: S311
    text = FILE.read_text("utf-8")
    yield {"kind": "file", "given": None, "expect": asdict(FOUND.range())}
    for _ in range(200):
        data = json.loads(text)
        for one in data["offers"]:
            if rng.random() < 0.5:
                one["price"] = f"{rng.uniform(20_000, 200_000):.{rng.choice((0, 2))}f}"
                one["kwh"] = rng.choice(("0", "2.56", "5.12", "10.24", "3.0721", "7"))
                one["kwh"] = one["kwh"] if rng.random() < 0.95 else "0"
                one["gst"] = rng.choice(("included", "included", "excluded"))
                one["warranty_years"] = rng.choice((None, rng.randint(1, 12)))
                one["marketplace"] = rng.random() < 0.3
                one["cycles"] = [
                    {
                        "claimed": rng.randint(1000, 9000),
                        "depth_percent": rng.choice((None, 80, 95)),
                    }
                    for _ in range(rng.randrange(3))
                ]
        data["highest_interest"]["percent"] = rng.choice(("8.65", "9", "12.5", "8.655", "0"))
        try:
            found: Any = asdict(read_offers(json.dumps(data)).range())
        except ValueError:
            found = None
        yield {"kind": "file", "given": data, "expect": found}


def main() -> None:
    for source in (cost_cases(), offer_cases(), file_cases()):
        for case in source:
            sys.stdout.write(json.dumps(case, separators=(",", ":")) + "\n")
    workers = os.cpu_count() if os.environ.get("CI") else 1
    with ProcessPoolExecutor(workers) as pool:
        for lines in pool.map(answer_chunk, range(CHUNKS)):
            sys.stdout.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
