"""Random made-up homes and answers with values on the edges, one JSON object a line, to a pipe.

Nothing is kept or shown. `random_cases.ts` works them out as well and says "equal" or "different".
"""

import json
import random
import sys
from dataclasses import asdict
from datetime import datetime

from batteryornot.answer import Option, Range, Results, answer, yearly_cost
from batteryornot.answer import _cut, _saves
from batteryornot.bill import Home, ways
from batteryornot.home import Battery, HomeYear, Session
from batteryornot.offers import FILE, read_offers
from batteryornot.tariff import load
from batteryornot.yearly import RUNS, yearly

SPAN = read_offers(FILE.read_text("utf-8")).range()
START = datetime(2026, 4, 1)
KINDS = [(t, s) for t in ("bihar-ds2", "kerala-lt1", "maharashtra-lt1b")
         for s in (None, *(x.id for x in load(t).solar))]


def refused(work):
    try:
        return work()
    except ValueError as error:
        return {"refused": str(error)}


def gap(g):
    return g.model_dump(mode="json")


def said(found):
    if isinstance(found, dict):
        return found
    margin = found.margin and [found.margin.numerator, found.margin.denominator]
    return asdict(found) | {"margin": margin}


def result(one, full):
    out = {k: getattr(one, k) for k in ("reading", "scheme", "disputed", "rules", "left_out")}
    out["without"] = {k: asdict(v) for k, v in one.without.items()}
    out["battery"] = [asdict(v) for v in one.battery]
    out["missing"] = [gap(g) if full else g.item for g in one.missing]
    return out


def a_home(rng, tariff_id, scheme):
    tariff = load(tariff_id)
    while True:
        phase = rng.choice(("single_phase", "three_phase"))
        contract = rng.choice((1000, 1001, 2000, 4999, 5000, 9999, 10_000, 10_001, 20_000, rng.randint(1000, 30_000)))
        solar = 0 if scheme is None else rng.choice((1000, 2000, 2001, 5000, 5001, 10_000, 10_001, rng.randint(1000, 20_000)))
        if solar > contract:
            contract = solar + rng.choice((0, 1, 500))
        home = Home(phase, contract, solar, scheme, prepaid=rng.random() < 0.3, urban=rng.random() < 0.5,
                    on_time_of_day=tariff_id == "bihar-ds2" or rng.random() < 0.6,
                    fixed_per_kw=rng.random() < 0.4, earlier_solar=rng.random() < 0.3)
        if not isinstance(refused(lambda: ways(home, tariff, START.date())), dict):
            return home


def a_year(rng, name):
    minutes = rng.choice((60, 60, 60, 60, 30))
    count = 365 * 24 * 60 // minutes
    a_day = 24 * 60 // minutes
    style = rng.choice(("zero", "flat", "round", "random", "random", "huge", "edge250"))
    level = {"zero": 0, "flat": rng.randint(1, 3000), "round": 50 * rng.randint(1, 60),
             "random": rng.randint(50, 3000), "huge": rng.randint(10**6, 4 * 10**7),
             "edge250": 0}[style]
    load_wh = []
    for i in range(count):
        if style == "edge250":
            # 250 units in a month of 30 days, give or take a watt-hour: the limit in Kerala's tariff
            step = i % (30 * a_day)
            load_wh.append(250_000 // (30 * a_day) + (step < 250_000 % (30 * a_day)))
        elif style in ("zero", "flat", "round"):
            load_wh.append(level * minutes // 60)
        else:
            load_wh.append(rng.randint(0, 2 * level) * minutes // 60)
    sunny = rng.choice((0, 50, 500, 1000))
    sun = [0 if not 6 <= (i % a_day) * minutes // 60 < 18 else rng.randint(0, sunny) * minutes // 60 for i in range(count)]
    cars, end = [], 0
    for day in range(364):
        if rng.random() < 0.5:
            continue
        arrive = max(end, day * a_day + rng.randrange(a_day))
        leave = arrive + rng.choice((1, 2, a_day // 2, rng.randint(1, a_day)))
        if leave > count:
            break
        cars.append(Session(arrive, leave, rng.choice((0, 1, 3300, 3301, 10_000, rng.randint(0, 60_000)))))
        end = leave
    grid = [True] * count
    if rng.random() < 0.4:
        for _ in range(rng.randint(1, 200)):
            at = rng.randrange(count)
            for k in range(at, min(count, at + rng.randint(1, 6))):
                grid[k] = False
    return HomeYear(name, START, minutes, tuple(load_wh), tuple(sun), tuple(cars), tuple(grid),
                    rng.choice(((), ("household use",), ("household use", "car sessions"))))


def spans_at_turns(rng, found, size):
    """Ranges whose price lies exactly where the answer turns, one paisa below it and one above."""
    fuel = next((g.highest for g in found[0].missing if g.highest), None)
    rate = rng.choice((0, fuel.with_duty if fuel else 0))
    wide = Range((0, 10**9), SPAN.years, SPAN.cycles, SPAN.interest)
    runs = _saves(rng.choice(found), (rate,), max)
    years, cycles, interest = rng.choice(((15, 6000, 0), (5, 2400, 865), (5, 6000, 0), (rng.randint(1, 25), rng.randint(300, 9000), rng.randint(0, 1500))))
    at = _cut(runs, wide, size, years, cycles, interest)
    out = [SPAN]
    for step in (-1, 0, 1):
        price = max(0, at + step)
        out.append(Range((price, price), (years, years), (cycles, cycles), (interest, interest), own=rng.random() < 0.5))
        out.append(Range((price, price + rng.choice((0, 1, 10**6))), (min(5, years), max(15, years)), (min(2400, cycles), max(cycles, 6000)), (0, max(interest, 865)), longest_assumed=rng.random() < 0.5))
    return out


def homes(first, last):
    for index in range(first, last):
        rng = random.Random(f"another look {index}")
        tariff_id, scheme = KINDS[index % len(KINDS)]
        home, made = a_home(rng, tariff_id, scheme), a_year(rng, f"h{index}")
        size = rng.choice((1, 2, 999, 1000, 2560, 5120, 10_240, rng.randint(1000, 40_000)))
        battery = Battery(size, rng.choice((1, 500, 2500, 5000, rng.randint(1, 20_000))),
                          rng.choice((0, 0, size, size // 3)), rng.choice((950, 1000, 1, rng.randint(1, 1000))), rng.choice((950, 1000, 1, rng.randint(1, 1000))))
        listed = list(range(len(RUNS))) if index % 5 == 0 else sorted(rng.sample(range(len(RUNS)), 12) + [0, 1])
        listed = sorted(set(listed) | {9})
        found = refused(lambda: yearly(home, battery, load(tariff_id), made, [RUNS[i] for i in listed]))
        case = {"kind": "home", "tariff": tariff_id, "home": asdict(home), "battery": asdict(battery),
                "made": asdict(made) | {"start": None}, "runs": listed}
        if isinstance(found, dict):
            yield case | {"expect": found}
            continue
        answers = []
        for span in spans_at_turns(rng, found, size):
            answers.append([asdict(span), said(refused(lambda: answer(found, span, size, simulated=made.simulated)))])
        yield case | {"expect": [result(one, False) for one in found], "answers": answers}


def made_up_answers(seed, count):
    """Savings that are exactly the battery's cost somewhere, half paise, zero and very large."""
    rng = random.Random(f"answers {seed}")
    gaps = [g for t in ("bihar-ds2", "kerala-lt1", "maharashtra-lt1b") for g in load(t).missing]
    fuel, rest = [g for g in gaps if g.highest], [g for g in gaps if not g.highest]
    for _ in range(count):
        size = rng.choice((1, 500, 1000, 5120, 10_240, rng.randint(1, 60_000)))
        big = rng.choice((1, 1, 1, 1000))
        low = rng.choice((0, 1, 1_250_000, rng.randint(0, 4_000_000)))
        years = sorted((rng.randint(1, 25), rng.randint(1, 25)))
        cycles = sorted((rng.randint(1, 9000), rng.randint(1, 9000)))
        rates = sorted((rng.choice((0, rng.randint(0, 3000))), rng.randint(0, 3000)))
        span = Range((low, low + rng.choice((0, 1, 957_000, 3_000_000))), tuple(years), tuple(cycles), tuple(rates),
                     longest_assumed=rng.random() < 0.5)
        if rng.random() < 0.3:
            span = Range(span.price[:1] * 2, span.years[:1] * 2, span.cycles, span.interest, own=True)
        missing = tuple(rng.sample(rest, rng.choice((0, 0, 1, 2)))) + ((rng.choice(fuel),) if rng.random() < 0.8 else ())
        base = rng.randint(10**5, 10**8) * big
        names = ["do nothing", "a", "b", "c"][: rng.randint(2, 4)]
        found = []
        for n in range(rng.choice((1, 1, 2, 3, 5))):
            without = {k: Option(base - rng.choice((0, 0, rng.randint(0, 10**5))), rng.choice((0, 42_373, rng.randint(0, 10**7))) * big) for k in names}
            runs = []
            for _ in range(rng.choice((1, 2, 5, 20))):
                given = rng.choice((0, 1, size, 365 * size, rng.randint(0, 10**7)))
                point = [rng.choice(axis) for axis in span.axes()]
                saves = yearly_cost(point[0], size, point[1], point[2], point[3], given) + rng.choice((-1, 0, 1, rng.randint(-10**5, 10**5)))
                cheapest = min(o.cost for o in without.values())
                runs.append(Option(cheapest - saves, rng.choice((0, 42_373, rng.randint(0, 10**7))) * big, given))
            found.append(Results(f"r{n}", without, tuple(runs), missing, rng.choice(("a", "b")), rng.random() < 0.3, rng.choice((None, "some rules")), None))
        words = said(refused(lambda: answer(found, span, size)))
        yield {"kind": "answer", "results": [result(one, True) for one in found], "span": asdict(span), "size": size, "expect": words}


def main():
    first, last, answers = (int(a) for a in sys.argv[1:4])
    for case in homes(first, last):
        sys.stdout.write(json.dumps(case, separators=(",", ":")) + "\n")
    for case in made_up_answers(first, answers):
        sys.stdout.write(json.dumps(case, separators=(",", ":")) + "\n")


if __name__ == "__main__":
    main()
