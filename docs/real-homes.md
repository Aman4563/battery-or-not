# Real homes: which ones count, and who sees them when

Written before any file with real homes was opened, and before any rule or planner ran on one. There is
no real home in this project yet. The code is
[`real_homes.py`](../src/batteryornot/real_homes.py).

## The data

The plan is to use the smart meters of [CEEW in Mathura and Bareilly](https://doi.org/10.7910/DVN/GOCHJH):
nearly 100 meters, a value every three minutes, May 2019 to October 2021. The code that reads the files
isn't written, because their format hasn't been seen.

**The year is April 2020 to March 2021, for every home.** Bills with solar are settled from April to
March, and this is the only such year that the data holds in full. **It is a Covid year.** People were at
home more than usual, so use may differ from other years. This is said beside every result.

## When a home is usable

A home is usable if all 12 months are. A month is usable if:

- at least 90% of its hours are good. An hour is good if at least 45 of its minutes have a good reading
- no gap is longer than 24 hours. A gap over a month's end counts in both months
- the meter shows some use. A month without any looks the same as a dead meter

A reading is good if it has a value that is zero or more. In a power cut no value is needed, and use is
a fault. A reading that came twice counts once. Where two readings disagree or overlap, neither counts.

A home is judged by the quality of its readings only: not by how much it uses, and not by what it could
save. The limits are our choice. A missing month is never made up. How the short gaps in a usable month
are filled will be settled and written here before any rule or planner runs on these homes.

## Three groups

Usable homes are put in order within each city by the SHA-256 of `battery-or-not, real homes, 2026-12-24`,
a `|` and the meter's name, exactly as the files give it. The first 20% are for validation, the next 20% for testing, and the rest for
tuning.

- **Tuning:** the simple rules get their settings here.
- **Validation:** the first gate is decided here.
- **Test:** opened once, at the end.

Each home gets a new name such as `home-007`. That keeps meter names out of the results. It doesn't hide
which meter it is from someone who has the public files, because anyone must be able to make the groups
again.

With fewer than 30 usable homes, each is reported as a case study, without intervals.

If all of them would take too long to run, a smaller set is fixed before the first run, by taking homes
in hash order. No reading of the rules is left out, because the gate needs them all.

## What the test can't show

The design planned to test on the last 12 usable months. That doesn't fit a year that is settled from
April to March, so the test homes are kept apart **by home and not by time**. The test shows how things
go in homes that were not seen before. It says nothing about another year, and all homes in a city share
the same weather.
