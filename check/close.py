"""Sentences worked out by hand first, and whether made-up homes reach "As billed here" with a multiple
that is not the one as billed. Prints words and ratios, never an amount.
"""

import re
import sys
from dataclasses import replace
from datetime import datetime, timedelta
from fractions import Fraction as F

from batteryornot.answer import Option, Results, answer
from batteryornot.bill import Home
from batteryornot.home import Battery, HomeYear
from batteryornot.offers import FILE, read_offers
from batteryornot.tariff import load
from batteryornot.yearly import yearly

SPAN = read_offers(FILE.read_text("utf-8")).range()
FREE = replace(SPAN, interest=(0, 0))
START = datetime(2026, 4, 1)
WHEN = [START + timedelta(hours=i) for i in range(365 * 24)]
GAPS = {name: load(name).missing for name in ("kerala-lt1", "bihar-ds2")}
FUEL = {name: next(g for g in gaps if g.highest) for name, gaps in GAPS.items()}
DUTY = next(g for g in GAPS["bihar-ds2"] if g.plain == "Bihar's electricity duty")
LEFT_OUT = " That leaves out installation and an inverter, and counts the whole stated size as usable."
RULES = " This is worked out under Kerala's 2025 rules, which are in dispute."


def made(without, battery, missing=(), **more):
    """Rupees, units billed and units given in a year."""
    options = [Option(c * 100, u * 1000) for c, u in without]
    names = ("do nothing", "charge the car later")
    both = dict(zip(names, options if len(options) > 1 else options * 2, strict=True))
    cost, units, given = battery
    run = Option(cost * 100, units * 1000, given * 1000)
    return Results(reading="one", without=both, battery=(run,), missing=tuple(missing), **more)


def say(name, found, expected):
    print(f"{name}: {'as worked out' if found == expected else 'NOT as worked out'}")


def words():
    net = {"scheme": "kerala-2025-net-billing", "disputed": True, "rules": "Kerala's 2025 rules"}
    fuel = [FUEL["kerala-lt1"]]
    base = [(60_000, 5000)]
    ask = lambda one, span=SPAN: answer([one], span, 5000).sentence
    say("dispute, far from paying", ask(made(base, (59_000, 5000, 0), fuel, **net)),
        "No. A 5 kWh battery doesn't pay for itself here, even at the lowest price and longest life we looked at." + RULES)
    say("dispute, near to paying", ask(made(base, (57_000, 5000, 0), fuel, **net)),
        "It depends on solar rules that are in dispute. As billed here, a 5 kWh battery doesn't pay, but it would only have to save more than 1.3 times as much." + RULES)
    say("dispute, just pays", ask(made(base, (30_000, 5000, 0), fuel, **net)),
        "It depends on solar rules that are in dispute. As billed here, a 5 kWh battery can pay, but not if it saved 7% less." + LEFT_OUT + RULES)
    say("an offer that pays", ask(made(base, (30_000, 5000, 1500)), SPAN.offer(70_000, "5", 5)),
        "Yes. Over the 5 years of its warranty, this 5 kWh offer can pay for itself here, also with a loan at up to 8.65%. That takes its price as the whole cost, and all of its stated size as usable.")
    say("an offer that ties", ask(made(base, (46_000, 5000, 0)), FREE.offer(70_000, "5", 5)),
        "No. Over the 5 years of its warranty, this 5 kWh offer doesn't pay for itself here. It would have to last 6 years.")
    say("pays only between the ends", ask(made([(60_000, 5000), (56_000, 11_780)], (52_500, 8390, 0), [FUEL["bihar-ds2"]])),
        "It depends on the fuel surcharge, which changes from month to month. Without it and at Rs 1.18 a unit, the highest that we found in an official text, a 5 kWh battery doesn't pay for itself here, even at the lowest price and longest life we looked at. In between it may." + LEFT_OUT)
    # As billed it saves 3,000 of 4,167: 1.38 times is needed. At Rs 1.18 a unit it saves 4,109: 1.01 times.
    start = "It depends on what isn't in this bill: Bihar's electricity duty. As billed here, a 5 kWh battery doesn't pay, but it would only have to save "
    close = made(base, (57_000, 4060, 0), [FUEL["bihar-ds2"], DUTY])
    say('"as billed here ... a little more" where 1.3 times is needed as billed', ask(close), start + "a little more.")
    say("the same home without a surcharge", ask(replace(close, missing=(DUTY,))), start + "more than 1.3 times as much.")


def needed(results, wh):
    """My own sum: how many times as much the closest run has to save as billed, at the kindest point."""
    price, years, cycles = SPAN.price[0], SPAN.years[1], SPAN.cycles[1]
    ratios = []
    for one in results:
        least = min(o.cost for o in one.without.values())
        for run in one.battery:
            saves = least - run.cost
            if saves > 0:
                life = min(F(years), F(cycles * wh, run.discharged_wh)) if run.discharged_wh else F(years)
                ratios.append(F(price * wh, 1000) / life / saves)
    return min(ratios, default=None)


def multiple(ratio):
    return "a little more" if ratio < F(11, 10) else f"more than {float(int(ratio * 10) / 10):g} times as much"


def homes(which):
    size = 5000
    if which == "bihar":
        tariff = load("bihar-ds2")
        for sun in (200, 230, 260, 300, 340, 380):
            home = Home("single_phase", 5000, 3000, "bihar-2018-same-zone", on_time_of_day=True)
            yield f"plant 3 kW, sun step {sun}", home, tariff, 500, sun
    else:
        tariff = load("kerala-lt1")
        for load_w in (250, 350):
            for sun in (300, 400, 600):
                home = Home("single_phase", 3000, 2000, "kerala-2025-net-billing", fixed_per_kw=True)
                yield f"use step {load_w}, sun step {sun}", home, tariff, load_w, sun
    del size


def reach(which):
    wrong = seen = 0
    for name, home, tariff, load_w, sun in homes(which):
        year = HomeYear("x", START, 60, (load_w,) * len(WHEN), tuple(sun if 9 <= t.hour < 17 else 0 for t in WHEN), (), (True,) * len(WHEN), ())
        results = yearly(home, Battery(5000, 2500), tariff, year)
        found = answer(results, SPAN, 5000)
        said = re.search(r"As billed here, .* would only have to save (.*?)\.(?: |$)", found.sentence)
        mine = needed(results, 5000)
        if not said:
            print(f"{which}, {name}: {found.verdict}, figures {found.figures}, no such sentence")
            continue
        seen += 1
        right = said[1] == multiple(mine)
        wrong += not right
        print(f"{which}, {name}: says {said[1]!r}, as billed it is {multiple(mine)!r}: {'equal' if right else 'DIFFERENT'}")
    print(f"{which}: {wrong} of {seen} such sentences are not as billed")


if __name__ == "__main__":
    words() if sys.argv[1] == "words" else reach(sys.argv[1])
