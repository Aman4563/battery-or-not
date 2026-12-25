# Real homes: which ones count, and who sees them when

The rules were written before any file with real homes was opened, and before any rule or planner ran on
one. What was added since stands under [Changes](#changes). The code is
[`real_homes.py`](../src/batteryornot/real_homes.py).

## The data

It comes from the smart meters of [CEEW in Mathura and Bareilly](https://doi.org/10.7910/DVN/GOCHJH):
84 meters, a value every three minutes, May 2019 to October 2021.

**Where the files come from.** The official archive is closed until January 2027. So the files are from a
[public copy](https://www.kaggle.com/datasets/jehanbhathena/smart-meter-data-mathura-and-bareilly), taken
on 25 December 2026. Their sizes agree with the
[official record](https://api.datacite.org/dois/10.7910%2Fdvn%2Fgochjh). The sums couldn't be compared yet.
Ours are in [`files.json`](../src/batteryornot/data/files.json), and a file that differs from them is
refused. To use the eight files, unpack them into `.cache/homes/files`. **Until the sums are compared with
the official ones, nothing worked out from the readings is a result.**

**Time zone.** The files name none. A reading that isn't marked as Indian time is refused, so plain UTC
can't slip through, and nothing is read before it is settled [which time the files are in](#what-the-files-mean).
A file that is wrong about its own time would still get past this.

**The year is April 2020 to March 2021, for every home.** Bills with solar are settled from April to
March, and this is the only such year that the data holds in full. **It is a Covid year.** People were at
home more than usual, so use may differ from other years. This is said beside every result.

## What the files mean

Which time the files are in, and what their columns mean, is found out from the tuning homes alone and
from what CEEW says about its meters. **This table was written before any reading was opened.**

| To find out | What is looked at | What would show it |
|---|---|---|
| Time | The grid's frequency on 5 April 2020, when people all over India switched off their lights from 21:00 to 21:09. There is one grid, so every meter sees the same | It was lowest at 20:49 and highest at 21:08 Indian time, [as reported then](https://ieefa.org/wp-content/uploads/2020/04/Power-System-Operator-Demonstrates-Fine-Art-of-Grid-Management_April-2020.pdf). In UTC that is 15:19 and 15:38. It must fit within 6 minutes, in both cities |
| Time, in every file | The hour with the least use, December to February | From midnight to 5 in Indian time. From 18 to 23 in UTC |
| Time, at the new year | The last row of a home in one year's file, and its first row in the next | Three minutes apart, if both files are in the same time |
| `t_kWh` | Whether it ever falls, and how it compares with volts × amps × 3 minutes | The use of three minutes falls as often as it rises, and is a little less than volts × amps. A running total never falls |
| No supply | [CEEW's report](https://www.ceew.in/sites/default/files/ceew-study-on-what-can-smart-meters-tell-us-report.pdf) shows a day on which the voltage "drops to zero" (annex 2) | Rows with zero volts and no use. Without such rows a missing row may be a cut, and nobody can tell |

If the three lines about the time don't agree, it stays open and no home is screened.

**How a row is read.** The code is [`meters.py`](../src/batteryornot/meters.py). A value that isn't a number
is no value. Rows that came twice, overlap or disagree are all handed on, and the rules below decide what
they are worth. A row that can't be placed stops the reading: one with too few or too many fields, or with
a time that can't be read. So does a last row that is cut off. The message names the file and the line, and
never what is in it, because the row may belong to a home that is kept apart.

## When a home is usable

A home is usable if all 12 months are. A month is usable if:

- at least 90% of its hours are good. An hour is good if at least 45 of its minutes have a good reading
- no gap is longer than 24 hours. A gap is a run of whole clock hours that aren't good, so a part hour with
  fewer than 45 good minutes belongs to it, and one with 45 ends it. A gap over a month's end counts in both
  months. Of a gap that runs past the start or the end of the year, only the hours inside the year count
- the meter shows some use, in a good hour or a bad one. A month without any looks the same as a dead meter

A reading is good if it has a value that is zero or more. In a power cut no value is needed, and use is
a fault. If the supply wasn't recorded, a value is enough. A reading that came twice counts once. Where two
readings disagree or overlap, neither counts, for the supply either.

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

**Bad hours** are filled with the average of the same hour on the nearest earlier day and the nearest
later day. That hour must be good on those days, and not a cut, and a filled hour is never copied. **The
day may be at most 14 days away.** That limit was set without seeing the data. If only one side has such
a day, it is copied. If neither has, the home is dropped. This holds for a bad hour in a cut as well: it
stays a cut, with the use that the home would normally have.

A filled hour carries a little of a later day, so a planner sees a trace of the future in it. At most 10% of
a month is filled. Copying the day before would avoid that, but it would favour a forecast that repeats
yesterday.

A filled hour is an average, so it is smoother than real use and easier to forecast. That slightly helps the
planner.

Beside each home's results stand:

- the share of hours that were filled
- the most days between a filled hour and one that it was filled from
- the minutes without a record of the supply in hours that count as on, part hours included
- the minutes recorded as off in hours that count as on
- the minutes not recorded as off in hours that count as a cut

## Three groups

**The groups are made before any home is screened.** Every meter in the list of files is put in order
within its city, by the SHA-256 of `battery-or-not, real homes, 2026-12-24`, a `|` and the meter's name,
exactly as the files give it. The first 20% are for validation, the next 20% for testing, and the rest
for tuning. That list is committed before any reading is opened. A home that turns out not to be usable
then drops out, and no other home moves. So after screening the sizes may not be exactly 60, 20 and 20%.

**The list is [`homes.json`](../src/batteryornot/data/homes.json).** It was made on 25 December 2026 from
the names of the meters alone: 46 in Bareilly and 38 in Mathura. `batteryornot homes list` makes it
again from the files. The names themselves are nowhere in this repository, only their hashes.

20% is rounded to the nearest whole home. A city with one or two meters has them all in tuning, and one
with three to seven has one each for validation and testing. If a group loses all its homes in a city,
none is moved in. If no validation home is left at all, nothing is decided.

- **Tuning:** the simple rules get their settings here.
- **Validation:** whether the learned policy is tried is decided here.
- **Test:** opened once, at the end.

The automatic quality check has to read the test homes' readings too. Until the end, all that is shown of
them is whether each is usable, and if not, why.

Each home gets a new name such as `home-007`. That keeps meter names out of the results. It doesn't hide
which meter it is from someone who has the public files, because anyone must be able to make the groups
again.

With fewer than 30 usable homes, each is reported as a case study, without intervals.

If all of them would take too long to run, a smaller set is taken in hash order within each group and
city, so that no group can disappear. Its size is fixed before any run on real homes. No reading of the
solar rules is left out, because the decision needs them all.

## Still open

For these homes: which dated tariff file is applied to their year, the size of the battery, the size of
the solar plant, the connected load, the car stays and the weather. All are fixed before the first run.

## What the test can't show

The first plan was to test on the last 12 usable months. That doesn't fit a year that is settled from
April to March, so the test homes are kept apart **by home and not by time**. The test shows how things
go in homes that were not seen before. It says nothing about another year, and all homes in a city share
the same weather.

## Changes

- **24 December 2026, after an independent review.** No file had been opened. The groups used to be made
  from the usable homes only, so dropping one home could move others. The 14-day limit, the time zone
  rule and the rule for small cities are new. The counts beside each home were of hours or of good
  minutes only, and are now of all minutes. The wording no longer leans on a private planning document.
  The git history has the earlier text.
- **24 December 2026, later.** A smaller set of homes is taken within each group and city, and not only
  within each city. The list of what is open names the tariff file and the battery.
- **25 December 2026.** The files are there, as a copy. The list of homes was made and committed before any
  reading was opened. After that, and still before any reading was opened, it was written down how the
  time and the meaning of the columns will be found out. No rule changed.
