"""Made-up homes worked out on paper first. Says "as worked out" or "not as worked out", no amount."""

import math
from dataclasses import replace
from datetime import datetime, timedelta

from batteryornot.answer import answer
from batteryornot.bill import Home
from batteryornot.home import Battery, HomeYear, Session
from batteryornot.offers import FILE, read_offers
from batteryornot.rules import FILL_WHEN_CHEAP
from batteryornot.tariff import load
from batteryornot.yearly import RUNS, yearly

SPAN = read_offers(FILE.read_text("utf-8")).range()
BIHAR = load("bihar-ds2")
START = datetime(2026, 4, 1)
WHEN = [START + timedelta(hours=i) for i in range(365 * 24)]
SERVED = {17, 18, 19, 20, 21, 22}


def home_year(load_w, sun=None, need=0, cut=()):
    cars = tuple(Session(d * 24 + 18, d * 24 + 31, need) for d in range(364)) if need else ()
    return HomeYear("x", START, 60, tuple(load_w(t.hour) for t in WHEN),
                    tuple(sun if sun and 9 <= t.hour < 17 else 0 for t in WHEN), cars,
                    tuple(t.hour not in cut for t in WHEN), ())


def say(name, right):
    print(f"{name}: {'as worked out' if right else 'NOT as worked out'}")


def saving(one):
    return min(o.cost for o in one.without.values()) - min(o.cost for o in one.battery)


def near(value, expected, by=0.01):
    return abs(value - expected) <= abs(expected) * by


def no_fuel(results):
    return [replace(r, missing=tuple(g for g in r.missing if not g.highest)) for r in results]


# Two dark hours each evening. On paper, in rupees a day: half a kW from 17 to 23 at 110%, filled at 80%.
city = Home("single_phase", 5000, on_time_of_day=True)
size = Battery(5000, 2500)
bright = yearly(city, size, BIHAR, home_year(lambda h: 500))
dark = yearly(city, size, BIHAR, home_year(lambda h: 500, cut=(19, 20)))
rate, fill = 7.42, 3 / 0.9025 * 7.42 * 0.8
kept = [r for r in RUNS if not r.export]
at = [r for r in kept if r.battery].index(next(r for r in kept if r.fill == (540, 1020) and r.give == (1020, 1380) and r.draw_most_w is None))
none = min(o.cost for o in dark[0].without.values())
say("cuts, saving without them", near(saving(bright[0]), 365 * 100 * (3 * rate * 1.1 - fill), 0.03))
say("cuts, the battery home pays more than the dark home", near(dark[0].battery[at].cost - none, 365 * 100 * (fill - 2 * rate * 1.1), 0.04))
say("cuts, the best run then saves nothing", saving(dark[0]) <= 0)

# With sun, and left-over units off-peak only: an offer that pays without cuts and not with them.
sunny = Home("single_phase", 5000, 3000, "bihar-2018-same-zone", on_time_of_day=True)
light = [r for r in yearly(sunny, size, BIHAR, home_year(lambda h: 500, 500)) if "same-zone" in r.reading]
gloom = [r for r in yearly(sunny, size, BIHAR, home_year(lambda h: 500, 500, cut=(19, 20))) if "same-zone" in r.reading]
offer = replace(SPAN, interest=(0, 0)).offer(60_000, "5", 5, 6000)
say("cuts, an offer pays without them and not with them",
    answer(no_fuel(light), offer, 5000).figures == "yes" and answer(no_fuel(gloom), offer, 5000).figures == "no")

# A rule that is not in the list: filled from 9 to 17, serves from 17 until it is empty, car at 23.
mine = replace(FILL_WHEN_CHEAP, fill=(540, 1020), give=(1020, 540), car_from=1380)
car_home = home_year(lambda h: 500, need=6500)
wide = Home("single_phase", 8000, on_time_of_day=True)
few = yearly(wide, size, BIHAR, car_home)
more = yearly(wide, size, BIHAR, car_home, [*RUNS, mine])
say("a missing rule saves about 31% more", near(saving(more[0]) / saving(few[0]), 1.31, 0.03))
say("a missing rule turns no into depends", (answer(few, SPAN, 5000).verdict, answer(more, SPAN, 5000).verdict) == ("no", "depends"))

# A home over its contract demand: the double charge ends with a battery, or with a higher contract.
big = Battery(6000, 2500)
year = home_year(lambda h: 4000 if h in (19, 20) else 300)
low = yearly(Home("single_phase", 2000, on_time_of_day=True), big, BIHAR, year)
high = yearly(Home("single_phase", 4000, on_time_of_day=True), big, BIHAR, year)
cost = lambda res: min(o.cost for o in res[0].without.values())
say("a higher contract saves Rs 160 a month without a battery", cost(low) - cost(high) == 12 * 16_000)
say("on the low contract a battery can pay", answer(low, SPAN, 6000).figures == "depends")
say("on the higher contract it does not", answer(high, SPAN, 6000).figures == "no")

# An offer: how long it would have to last, as billed and at the highest surcharge.
paise = saving(light[0])
units = min(o.billed_wh for o in light[0].without.values()) - min(o.billed_wh for o in light[0].battery)
price = 100_000
billed, top = (math.ceil(price * 100 / (paise + units * s / 100_000)) for s in (0, 11_800))
found = answer(light, replace(SPAN, interest=(0, 0)).offer(price, "5", 5, 6000), 5000)
say("the years named for an offer are those at the highest surcharge", f"last {top} years" in found.sentence and billed > top and "surcharge" not in found.sentence)
