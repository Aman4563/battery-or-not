#!/usr/bin/env python3
"""Look for signs of which time the meters' files are in, and of what their columns mean.

Usage: uv run python scripts/check_meaning.py [folder with the files]

docs/real-homes.md says what was to be looked at, written before any reading was opened, and what
was found. This prints the numbers that stand there. It sees the tuning homes only.
"""

import sys
from array import array
from collections import Counter, defaultdict
from collections.abc import Iterator, Mapping, Sequence
from datetime import date, datetime, timedelta
from itertools import pairwise
from math import sqrt
from operator import mul
from pathlib import Path
from statistics import mean, median

from batteryornot.cli import HOMES
from batteryornot.listing import holding, homes
from batteryornot.real_homes import days_not_in_source
from batteryornot.screening import tuning_days, tuning_rows

SLOTS = 480
"""Rows in a day, one for every three minutes."""
LIGHTS_OFF = date(2020, 4, 5)
NEW_YEARS = (date(2020, 1, 1), date(2021, 1, 1))
AROUND = timedelta(days=18)
ENOUGH = 5
"""An average day needs this many values at every time of day."""
TO_UTC = 110
"""Rows between Indian time and UTC: five and a half hours."""
MOST = 120

CITY = {home.home: home.city for home in homes()}


def largest_rises(hertz: Mapping[int, float]) -> list[int]:
    """From which row on the frequency rises most within 18 minutes, and the next largest rise.

    Two rows are averaged at both ends. The second rise is at least 42 minutes from the first.
    """

    def about(slot: int) -> float | None:
        there = [hertz[one] for one in (slot, slot + 1) if one in hertz]
        return mean(there) if there else None

    rises = {}
    for slot in range(SLOTS - 7):
        low, high = about(slot), about(slot + 6)
        if low is not None and high is not None:
            rises[slot] = high - low
    first = max(rises, key=lambda slot: rises[slot])
    others = [slot for slot in rises if abs(slot - first) >= 14]
    return [first, max(others, key=lambda slot: rises[slot])]


def fits(one: Sequence[float], other: Sequence[float], most: int = MOST) -> dict[int, float]:
    """How well two average days fit if `one` is taken to run so many rows later. 1 is perfect."""

    def even(day: Sequence[float]) -> list[float]:
        middle = mean(day)
        size = sqrt(sum((value - middle) ** 2 for value in day))
        return [(value - middle) / size for value in day]

    a, twice = even(one), even(other) * 2
    found = {}
    for late in range(-most, most + 1):
        start = -late % SLOTS
        found[late] = sum(map(mul, a, twice[start : start + SLOTS]))
    return found


class AverageDay:
    def __init__(self) -> None:
        self.sums = array("d", bytes(8 * SLOTS))
        self.counts = [0] * SLOTS

    def whole(self) -> list[float] | None:
        if min(self.counts) < ENOUGH:
            return None
        return [total / count for total, count in zip(self.sums, self.counts, strict=True)]


class Seen:
    """What is kept of the rows. A home goes by its name in our list."""

    def __init__(self) -> None:
        self.rows: Counter[str] = Counter()
        self.without_a_value = 0
        self.evening: defaultdict[str, dict[int, float]] = defaultdict(dict)
        """The frequency on the day of the lights."""
        self.winter: defaultdict[tuple[str, int], list[float]] = defaultdict(lambda: [0.0, 0])
        """For each file and hour, December to February: the use and the number of rows."""
        self.last: dict[tuple[str, str], tuple[datetime, float]] = {}
        self.first: dict[tuple[str, str], datetime] = {}
        self.moves: Counter[str] = Counter()
        self.kwh = 0.0
        self.volts_times_amps = 0.0
        self.dark = 0
        self.dark_with_use = 0
        self.days: defaultdict[tuple[str, date], float] = defaultdict(float)
        """The use of each home on each day that it has rows for."""
        self.average: defaultdict[tuple[str, str], AverageDay] = defaultdict(AverageDay)
        """The grid's frequency, for each home and stretch of time."""


def stretches(day: date) -> list[str]:
    """The month, and the days before or after a new year."""
    found = [f"{day:%Y-%m}"]
    for new_year in NEW_YEARS:
        if new_year - AROUND <= day < new_year:
            found.append(f"before {new_year.year}")
        elif new_year <= day < new_year + AROUND:
            found.append(f"after {new_year.year}")
    return found


def look(folder: Path) -> Seen:
    seen = Seen()
    names: dict[date, list[str]] = {}
    for path, home, row in tuning_rows(holding("readings", folder), homes()):
        name, at, slot = home.home, row.at, row.at.hour * 20 + row.at.minute // 3
        if at.minute % 3 or at.second:
            raise SystemExit("a stamp is not a multiple of three minutes")
        if row.kwh is None or row.volts is None or row.amps is None or row.hertz is None:
            seen.without_a_value += 1
            continue
        day, file = at.date(), path.stem
        seen.rows[name] += 1
        seen.days[name, day] += row.kwh
        if at.month in (12, 1, 2):
            hour = seen.winter[file, at.hour]
            hour[0] += row.kwh
            hour[1] += 1
        if (before := seen.last.get((file, name))) is None:
            seen.first[file, name] = at
        else:
            if at <= before[0]:
                raise SystemExit("a stamp came twice, or runs backwards")
            seen.moves[
                "falls" if row.kwh < before[1] else "rises" if row.kwh > before[1] else ""
            ] += 1
        seen.last[file, name] = (at, row.kwh)
        seen.kwh += row.kwh
        seen.volts_times_amps += row.volts * row.amps
        if row.volts == 0:
            seen.dark += 1
            seen.dark_with_use += row.kwh > 0
        if 45 < row.hertz < 55:
            if day == LIGHTS_OFF:
                seen.evening[name][slot] = row.hertz
            if day not in names:
                names[day] = stretches(day)
            for stretch in names[day]:
                average = seen.average[name, stretch]
                average.sums[slot] += row.hertz
                average.counts[slot] += 1
    return seen


def clock(slot: int) -> str:
    return f"{slot // 20:02}:{slot % 20 * 3:02}"


def as_written(seen: Seen) -> Iterator[str]:
    for city in sorted(set(CITY.values())):
        there = [hertz for name, hertz in seen.evening.items() if CITY[name] == city]
        middle = {
            slot: median(values)
            for slot in range(SLOTS)
            if (values := [hertz[slot] for hertz in there if slot in hertz])
        }
        low, high = min(middle, key=lambda s: middle[s]), max(middle, key=lambda s: middle[s])
        yield (
            f"5 April 2020, {city}, middle of {len(there)} homes: "
            f"lowest at {clock(low)}, highest at {clock(high)}"
        )
    files = sorted({file for file, _ in seen.first})
    for file in files:
        watts = {
            hour: 20_000 * seen.winter[file, hour][0] / seen.winter[file, hour][1]
            for hour in range(24)
        }
        least = min(watts, key=lambda hour: watts[hour])
        night = min(range(5), key=lambda hour: watts[hour])
        yield (
            f"{file}, December to February: least use at {least}:00 ({watts[least]:.1f} W), "
            f"at night at {night}:00 ({watts[night]:.1f} W)"
        )
    for city in sorted(set(CITY.values())):
        of_city = sorted(
            {file for file, name in seen.first if CITY[name] == city}, key=lambda file: file[-4:]
        )
        for one, other in pairwise(of_city):
            gaps = [
                (seen.first[other, name] - seen.last[one, name][0]) / timedelta(minutes=1)
                for name in CITY
                if (one, name) in seen.first and (other, name) in seen.first
            ]
            yield (
                f"{one} to {other}: {len(gaps)} homes in both, {gaps.count(3)} three minutes "
                f"apart, {sum(gap >= 24 * 60 for gap in gaps)} with a day or more missing between"
            )
    yield (
        f"t_kWh falls {seen.moves['falls']:,} times and rises {seen.moves['rises']:,} times. "
        f"It is {1000 * seen.kwh / (seen.volts_times_amps / 20):.2f} of volts x amps x 3 minutes"
    )
    yield (
        f"zero volts: {seen.dark:,} of {seen.rows.total():,} rows, "
        f"{seen.dark_with_use:,} of them with use"
    )


def afterwards(seen: Seen, folder: Path) -> Iterator[str]:
    rises = {
        name: largest_rises(hertz) for name, hertz in seen.evening.items() if len(hertz) >= 300
    }
    evening = sorted(first for first, _ in rises.values() if first >= 18 * 20)
    yield (
        f"5 April 2020, {len(rises)} homes one by one: the largest rise starts from "
        f"{clock(evening[0])} to {clock(evening[-1])} in {len(evening)} of them, in the middle at "
        f"{clock(round(median(evening)))}"
    )
    for name, (first, second) in rises.items():
        if first < 18 * 20:
            yield f"  {name}: the largest starts at {clock(first)}, the next at {clock(second)}"
    whole = {key: day for key, one in seen.average.items() if (day := one.whole())}
    for new_year in NEW_YEARS:
        both = [
            fits(whole[name, f"after {new_year.year}"], whole[name, f"before {new_year.year}"])
            for name in seen.rows
            if (name, f"after {new_year.year}") in whole
            and (name, f"before {new_year.year}") in whole
        ]
        best = [max(fit, key=lambda late: fit[late]) for fit in both]
        far = max(
            value for fit in both for late, value in fit.items() if abs(abs(late) - TO_UTC) < 3
        )
        near = [fit[late] for fit, late in zip(both, best, strict=True)]
        yield (
            f"the grid's average day before and after New Year {new_year.year}, {len(both)} homes: "
            f"fits best when moved by {3 * min(best)} to {3 * max(best)} minutes "
            f"({min(near):.2f} to {max(near):.2f}), and by five and a half hours at most {far:.2f}"
        )
    fullest = max(sorted(seen.rows), key=lambda name: seen.rows[name])
    apart: defaultdict[str, dict[str, int]] = defaultdict(dict)
    for (name, stretch), day in whole.items():
        if stretch[0].isdigit() and (fullest, stretch) in whole:  # a month
            fit = fits(day, whole[fullest, stretch])
            apart[name][stretch] = 3 * max(fit, key=lambda late: fit[late])
    changes = [max(one.values()) - min(one.values()) for one in apart.values() if len(one) > 1]
    yield (
        f"stamps against those of {fullest}, month by month, {len(changes)} homes: the distance "
        f"changes by 3 minutes at most in {sum(change <= 3 for change in changes)}, by 6 to 15 in "
        f"{sum(3 < change <= 15 for change in changes)}, by more in "
        f"{sum(change > 15 for change in changes)}"
    )
    months = {
        month: {name: one[month] for name, one in apart.items() if month in one}
        for month in sorted({month for one in apart.values() for month in one})
    }
    widest = {month: max(one.values()) - min(one.values()) for month, one in months.items()}
    for month in ("2020-04", max(widest, key=lambda month: widest[month])):
        yield f"  two homes are up to {widest[month]} minutes apart in {month}"
    theirs = {
        (home.home, day.day): day.kwh for home, day in tuning_days(holding("days", folder), homes())
    }
    both_days = theirs.keys() & seen.days.keys()
    most = max(abs((theirs[key] or 0) - seen.days[key]) for key in both_days)
    yield (
        f"the source's daily sums: {len(both_days):,} days in both, at most {1000 * most:.1f} Wh "
        f"apart, {len(theirs.keys() ^ seen.days.keys())} days in one of them only"
    )
    with_rows: defaultdict[str, set[date]] = defaultdict(set)
    for name, on in seen.days:
        with_rows[name].add(on)
    for city in sorted(set(CITY.values())):
        inside = [name for name in seen.rows if CITY[name] == city]
        days = days_not_in_source(with_rows[name] for name in inside)
        gone = [f"{day:%d %b %Y}" for day in sorted(days)]
        yield f"{city}: {len(gone)} days of the year are missing in all {len(inside)} homes: " + (
            ", ".join(gone[:8]) + (f" ... {gone[-1]}" if len(gone) > 8 else "")
        )


def main() -> int:
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else HOMES
    seen = look(folder)
    print(f"{len(seen.rows)} tuning homes, {seen.rows.total():,} rows", end="")
    print(f", and {seen.without_a_value} without all four values")
    print("\nAs written before:")
    for line in as_written(seen):
        print(line)
    print("\nLooked at afterwards:")
    for line in afterwards(seen, folder):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
