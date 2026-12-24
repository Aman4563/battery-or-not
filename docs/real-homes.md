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
a fault. If the supply wasn't recorded, a value is enough. A reading that came twice counts once. Where two readings disagree or overlap, neither counts.

A home is judged by the quality of its readings only: not by how much it uses, and not by what it could
save. **The limits of 45 minutes, 90% and 24 hours are our choice, and were set without seeing the data.**
A missing month is never made up.

Homes that are dropped are counted by reason. A home dropped for a month without any use may have been
empty and not faulty, which can happen in a Covid year. That is said beside the count.

## From readings to hours

These rules use nothing but the home's own readings: no planner, no tariff and no cost.

**Power cuts.** The simulator has the grid on or off for a whole hour. An hour is a cut if the supply was
off for more than half of its good minutes. In a bad hour, the minutes with a record of the supply are
used, whether they have a value or not. With no record at all the supply counts as on, so **power cuts can
be undercounted**: missing readings may well be cuts.

**Use during a cut** is what the home got, and not what it wanted. So what a battery is worth as a backup
may be understated.

**Hours with 45 to 59 good minutes** are scaled up to 60. A cut hour is never scaled, since little use is
real there and not missing.

**Bad hours** are filled with the average of the same hour on the nearest earlier day and the nearest later
day. That hour must be good on those days, and not a cut, and a filled hour is never copied. If only one
side has such a day, it is copied. If neither has, the home is dropped. This holds for a bad hour in a cut
as well: it stays a cut, with the use that the home would normally have.

A filled hour carries a little of a later day, so a planner sees a trace of the future in it. At most 10% of
a month is filled. Copying the day before would avoid that, but it would favour a forecast that repeats
yesterday.

Beside each home's results stand:

- the share of hours that were filled
- the hours without a record of the supply, which count as on
- the minutes without supply in hours that count as on
- the minutes that weren't recorded as off in hours that count as a cut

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
