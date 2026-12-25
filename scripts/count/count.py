"""Counts homes with whole years of readings. Only whether a reading is there, never its size.

The log gets counts, dates, column names and survey categories. No name of a home, no value.

The rules (docs/real-homes.md on the branch real-homes-data), fixed before the first run:
an hour is good if at least 45 of its minutes have a reading; a month needs 90% good hours and no run
of more than 24 hours that aren't good; a reading is there if its value is a number of zero or more.
For a running total (Sri Lanka) an hour is good if both its ends are there: a reading stamped within
5 minutes of the full hour. A second count takes the stamp exactly. London's half hours are stamped at
their end, and an hour needs both. The rule that a month must show some use is left out: it needs values.
"""

import csv
import hashlib
import io
import math
import re
import sys
import zipfile
from calendar import monthrange
from collections import Counter
from datetime import date, datetime, timedelta

SL_FIRST = datetime(2023, 10, 1)
SL_MONTHS = [(2023, m) for m in (10, 11, 12)] + [(2024, m) for m in range(1, 13)]
LONDON_MONTHS = [(2013, m) for m in range(1, 13)]
DATE_FORMATS = ["%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%d-%m-%Y", "%Y/%m/%d", "%d-%b-%y", "%d-%b-%Y"]
TOLERANCES = (5, 0)


def shape(text):
    return re.sub(r"[A-Za-z]", "a", re.sub(r"\d", "#", text))


def there(text):
    try:
        value = float(text)
    except ValueError:
        return False
    return math.isfinite(value) and value >= 0


def hours_of(months):
    return sum(monthrange(*m)[1] * 24 for m in months)


def month_ok(good, months, dropped):
    """For each month whether it is usable. `good` holds one byte per hour from the first month on.
    Hours of dropped days are cut out before shares and gaps are counted.
    """
    labels, kept = [], []
    at = 0
    for index, month in enumerate(months):
        for day in range(1, monthrange(*month)[1] + 1):
            if date(*month, day) not in dropped:
                labels.extend([index] * 24)
                kept.extend(good[at : at + 24])
            at += 24
    total, fine = Counter(labels), Counter(label for label, g in zip(labels, kept) if g)
    bad = {i for i in range(len(months)) if not total[i] or fine[i] * 10 < 9 * total[i]}
    for run in re.finditer(rb"\x00{25,}", bytes(kept)):
        bad.update(labels[run.start() : run.end()])
    return [i not in bad for i in range(len(months))]


def longest(flags):
    best = run = 0
    for flag in flags:
        run = run + 1 if flag else 0
        best = max(best, run)
    return best


def report(title, homes, months, dropped, groups):
    """`homes` maps a name to its hours. `groups` maps a label to a set of names."""
    print(f"\n=== {title} ===")
    print("days cut out of the calendar:", len(dropped))
    for label, names in groups.items():
        chosen = [homes[n] for n in names]
        runs = Counter()
        windows = Counter()
        anywhere = 0
        offsets = []
        at = 0
        for month in months:
            offsets.append(at)
            at += monthrange(*month)[1] * 24
        for good in chosen:
            runs[longest(month_ok(good, months, dropped))] += 1
            has = False
            # Each window is judged alone: a gap counts only with its hours inside the window.
            for start in range(len(months) - 11):
                window = months[start : start + 12]
                part = good[offsets[start] : offsets[start] + hours_of(window)]
                if all(month_ok(part, window, dropped)):
                    windows[start] += 1
                    has = True
            anywhere += has
        print(f"\n[{label}] homes: {len(chosen)}")
        each = [month_ok(good, months, dropped) for good in chosen]
        print("  homes usable in each month:", " ".join(f"{y}-{m:02d}:{sum(f[i] for f in each)}" for i, (y, m) in enumerate(months)))
        print("  longest run of usable months -> homes:", dict(sorted(runs.items())))
        for start in range(len(months) - 11):
            print(f"  12 usable months from {months[start][0]}-{months[start][1]:02d}: {windows[start]}")
        print("  homes with 12 usable months from any start:", anywhere)


def empty_days(homes, months):
    seen = bytearray(hours_of(months))
    for good in homes:
        for i, g in enumerate(good):
            if g:
                seen[i] = 1
    first = date(*months[0], 1)
    return {first + timedelta(days=d) for d in range(len(seen) // 24) if not any(seen[d * 24 : d * 24 + 24])}


def sha(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        while block := f.read(1 << 20):
            digest.update(block)
    return digest.hexdigest()


def key_of(name):
    """One home's name can be written in more than one way: with spaces, or as a decimal number."""
    return re.sub(r"\.0+$", "", name.strip()).upper()


def name_report(archive, per_file):
    """How names are written and how far the tables share them. Shapes and counts, never a name."""
    others = {}
    for member in archive.namelist():
        short = member.rsplit("/", 1)[-1]
        if re.search(r"(smart_6hour_\d|monthly_consumption|survey_dates)\.csv$", short):
            rows = rows_of(archive, member)
            at = next(rows).index("household_ID")
            others[short] = {r[at] for r in rows if len(r) > at}
    tables = {**per_file, **others}
    for label, names in sorted(tables.items()):
        print(f"names in {label}: {len(names)}, shapes {Counter(shape(n) for n in names).most_common(6)}")
    for label, group in (("as written", tables), ("normalised", {k: {key_of(n) for n in v} for k, v in tables.items()})):
        print(f"shared names, {label}:")
        fifteen = sorted(per_file)
        for i, one in enumerate(fifteen):
            for two in fifteen[i + 1 :] + sorted(others):
                print(f"  {one} & {two}: {len(group[one] & group[two])}")
        union = set().union(*(group[f] for f in fifteen))
        print(f"  all 15-minute files together: {len(union)} homes")


def rows_of(archive, member):
    with archive.open(member) as raw:
        yield from csv.reader(io.TextIOWrapper(raw, encoding="utf-8-sig", errors="replace", newline=""))


def sri_lanka(path):
    print("sha256", sha(path))
    archive = zipfile.ZipFile(path)
    names = [n for n in archive.namelist() if re.search(r"15min_interval/smart_15min_\d\.csv$", n)]
    span = hours_of(SL_MONTHS)
    # Per home: for each tolerance, one byte per full hour, 1 if a reading is there.
    ends = {}
    any_reading = bytearray(span // 24)
    date_cache, time_cache = {}, {}
    per_file = {}
    for member in sorted(names):
        rows = rows_of(archive, member)
        head = next(rows)
        col = {name: i for i, name in enumerate(head)}
        h, d, t, v, o, s = (col[k] for k in ("household_ID", "date", "time", "importkwh(kwh)", "obis", "timestamp"))
        named = per_file[member.rsplit("/", 1)[-1]] = set()
        shapes, obis, minutes, stats = Counter(), Counter(), Counter(), Counter()
        for row in rows:
            stats["rows"] += 1
            if len(row) != len(head):
                stats["rows of a wrong length"] += 1
                continue
            if stats["rows"] <= 200000:
                shapes[(shape(row[d]), shape(row[t]), shape(row[s]))] += 1
                obis[row[o]] += 1
            day = date_cache.get(row[d])
            if day is None:
                for form in DATE_FORMATS:
                    try:
                        found = datetime.strptime(row[d], form)
                    except ValueError:
                        continue
                    if date(2023, 10, 1) <= found.date() <= date(2024, 12, 31):
                        day = (found - SL_FIRST).days
                        break
                date_cache[row[d]] = day = -1 if day is None else day
            clock = time_cache.get(row[t])
            if clock is None:
                m = re.fullmatch(r"(\d{1,2}):(\d\d)(?::(\d\d)(?:\.\d+)?)?", row[t].strip())
                clock = int(m[1]) * 60 + int(m[2]) if m and int(m[1]) < 24 else -1
                time_cache[row[t]] = clock
            if day < 0 or clock < 0:
                stats["rows with a date or time outside the range or unread"] += 1
                continue
            minute = clock % 60
            minutes[minute] += 1
            if not there(row[v]):
                stats["rows without a value"] += 1
                continue
            any_reading[day] = 1
            named.add(row[h])
            name = key_of(row[h])
            home = ends.get(name)
            if home is None:
                home = ends[name] = [bytearray(span + 1) for _ in TOLERANCES]
                home.append(bytearray((span + 1) * 4))
            quarter = (day * 1440 + clock) // 15
            if quarter < len(home[-1]):
                stats["readings at a time already read for this home"] += home[-1][quarter]
                home[-1][quarter] = 1
            off = min(minute, 60 - minute)
            if off <= TOLERANCES[0]:
                hour = (day * 1440 + clock + 30) // 60
                if hour <= span:
                    home[0][hour] = 1
                    if off == 0:
                        home[1][hour] = 1
        print("\nfile", member.rsplit("/", 1)[-1], dict(stats))
        print("  shapes of date, time, timestamp (first rows):", shapes.most_common(6))
        print("  register codes (first rows):", obis.most_common(8))
        common = minutes.most_common(8)
        print("  most common minutes of the hour:", common, "distinct:", len(minutes))

    name_report(archive, per_file)
    survey = {}
    for member in archive.namelist():
        if re.search(r"survey_data/wave_\d/.*(generation|ac_roster)[^/]*\.csv$", member):
            rows = rows_of(archive, member)
            survey[member.rsplit("/", 1)[-1]] = (next(rows), list(rows))
    solar, with_ac, asked = set(), set(), set()
    marks = re.compile(r"^(generate_electicity_using_solar|had_solar|installed_a_solar|still_have_the_solar)")
    for name, (head, rows) in sorted(survey.items()):
        key = head.index("household_ID")
        rows = [r[:key] + [key_of(r[key])] + r[key + 1 :] for r in rows]
        if "ac_roster" in name:
            with_ac.update(r[key] for r in rows)
            continue
        asked.update(r[key] for r in rows)
        for i, column in enumerate(head):
            if not marks.match(column):
                continue
            answers = Counter(r[i] for r in rows)
            print(f"survey {name} {column}: {answers.most_common(8)}")
            solar.update(r[key] for r in rows if r[i].strip().lower() in {"yes", "1", "1.0", "true"})

    metered = set(ends)
    print("\nhomes in the 15-minute files with a reading:", len(metered))
    print("of them in the survey's generation tables:", len(metered & asked))
    print("of them marked as having solar:", len(metered & solar))
    print("of them with an air conditioner listed:", len(metered & with_ac))
    first = SL_FIRST.date()
    last = max(i for i, seen in enumerate(any_reading) if seen)
    # Days after the last reading are not cut out: there the source has ended.
    silent = {first + timedelta(days=i) for i in range(last + 1) if not any_reading[i]}
    print("last day with a reading:", first + timedelta(days=last))
    print("days on which no home has a reading:", len(silent))
    print(" ", ", ".join(str(d) for d in sorted(silent)))

    for k, tolerance in enumerate(TOLERANCES):
        homes = {n: bytes(a & b for a, b in zip(e[k][:-1], e[k][1:])) for n, e in ends.items()}
        groups = {"all": metered, "without solar": metered - solar, "without solar, with AC": (metered - solar) & with_ac}
        for label, dropped in (("no day cut out", set()), ("days without any reading cut out", silent)):
            report(f"Sri Lanka, stamps within {tolerance} min, {label}", homes, SL_MONTHS, dropped, groups)


def london(path):
    print("sha256", sha(path))
    archive = zipfile.ZipFile(path)
    member = next(n for n in archive.namelist() if n.endswith(".csv"))
    rows = rows_of(archive, member)
    head = next(rows)
    slots = 365 * 48
    halves = [bytearray(slots) for _ in head[1:]]
    first = datetime(2013, 1, 1)
    count = Counter()
    for row in rows:
        stamp = datetime.strptime(row[0][:19], "%Y-%m-%d %H:%M:%S")
        slot = int((stamp - first).total_seconds()) // 1800 - 1  # stamped at its end
        count["rows"] += 1
        if not 0 <= slot < slots or stamp.minute % 30 or len(row) != len(head):
            count["rows left out"] += 1
            continue
        for i, text in enumerate(row[1:]):
            if there(text):
                halves[i][slot] = 1
    print("London file:", dict(count), "home columns:", len(halves))
    homes = {i: bytes(a & b for a, b in zip(h[::2], h[1::2])) for i, h in enumerate(halves)}
    silent = empty_days(homes.values(), LONDON_MONTHS)
    print("days on which no home has a whole hour:", len(silent), sorted(map(str, silent)))
    for label, dropped in (("no day cut out", set()), ("days without any reading cut out", silent)):
        report(f"London 2013, {label}", homes, LONDON_MONTHS, dropped, {"all": set(homes)})


if __name__ == "__main__":
    try:
        {"sri-lanka": sri_lanka, "london": london}[sys.argv[1]](sys.argv[2])
    except Exception as error:  # a message could carry a value or a name, so only type and place
        trace = error.__traceback__
        while trace.tb_next:
            trace = trace.tb_next
        sys.exit(f"failed: {type(error).__name__} at line {trace.tb_lineno}")
