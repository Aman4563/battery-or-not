# Real homes: which ones count, and who sees them when

The rules were written before any file with real homes was opened, and before any rule or planner ran on
one. **One rule was changed after it was seen which days are missing, and in which tuning homes,** and before
any cost was worked out for a real home. That, and what was added since, stands under [Changes](#changes). The
code is [`real_homes.py`](../src/batteryornot/real_homes.py). How many homes can be used, and why the others
can't, is on [a page of its own](data-profile.md).

## The data

It comes from the smart meters of [CEEW in Mathura and Bareilly](https://doi.org/10.7910/DVN/GOCHJH):
84 meters, a value every three minutes, May 2019 to October 2021.

**Where the files come from.** The official archive is closed until January 2027. So the files are from a
[public copy](https://www.kaggle.com/datasets/jehanbhathena/smart-meter-data-mathura-and-bareilly), taken
on 25 December 2026. **Don't look into the files by hand or in a preview: their first rows belong to test
homes.** Annex 2 of CEEW's report, linked further down, shows a day of one, too, and annex 7 names another.

All eight files have the name, the size and the MD5 sum that the archive gives for its originals. The archive's
sums are in the machine-readable record inside
[its own page, as saved on 20 November 2024](https://web.archive.org/web/20241120200750/https://dataverse.harvard.edu/dataset.xhtml?persistentId=doi:10.7910/DVN/GOCHJH).
Ours are in [`files.json`](../src/batteryornot/data/files.json), and a file with another sum is refused.
To use the files, unpack them into `.cache/homes/files`. **Until the archive is open again and has confirmed the
sums itself, nothing worked out from the readings is a result.**

One text is missing in the copy: `CEEW - ReadMe.txt`, of 4,436 bytes, which may describe the data. The
[official record](https://api.datacite.org/dois/10.7910%2Fdvn%2Fgochjh) counts ten files. The tenth is a text of
4,440 bytes, perhaps an earlier version of the same one. That record gives no names, and the archive's page
doesn't list it. Of our files, four have the same size in that record. The other four are kept there in another
format, and agree once quotation marks and line ends are allowed for. So for these four, a later comparison of
the sums needs the archive's original files.

**Time zone.** The files name none. Their stamps are read as Indian time, as they stand, and nothing is
corrected. This was [set by decision](#changes), because the [test written for it](#what-the-files-mean) was
not met. A reading that isn't marked as Indian time is refused, so plain UTC can't slip through.

**The year is April 2020 to March 2021, for every home.** Bills with solar are settled from April to
March, and no other such year is in the data. It lacks [some days](#days-that-the-source-doesnt-have) of
this one. **It is a Covid year.** People were at home more than usual, so use may differ from other years.
This is said beside every result.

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

Added on 26 December 2026: don't look at annexes 2 and 7 of that report. The day in annex 2 is from a test home,
and annex 7 names another.

### What was found

This is from 25 December 2026 and from the 50 tuning homes only.
[`check_meaning.py`](../scripts/check_meaning.py) prints the numbers from the files. The table above stands
as it was written.

| To find out | What was found | Met as written? |
|---|---|---|
| Time | The middle value of the homes was lowest at 21:00 and highest at 21:18 in Bareilly, and at 20:51 and 21:21 in Mathura | **No.** It is up to 13 minutes late, and 6 were allowed |
| Time, in every file | The least use is between 1:00 and 5:00 in five files. In Bareilly in 2021 it is at 16:00, with 209 W against 212 W at night | **No,** not in every file |
| Time, at the new year | Three minutes apart in every home that has rows on both sides | **It shows nothing.** Each file is cut at its own midnight, so it would look the same if two files were in different times. The line was badly chosen |
| `t_kWh` | It falls 3.8 million times and rises 3.6 million times. In all it is 0.88 of volts × amps × 3 minutes | **Yes.** It is the use of three minutes, in kWh |
| No supply | 967,268 of 12.5 million rows have zero volts, and 99.5% of these have no use | **Yes.** The others count as faulty by the rules below |

**So by this test it stayed open which time the files are in**, and by the sentence above the table no home
would be screened. That was set aside [by decision](#changes) on 26 December 2026.

### Looked at afterwards

This was not written down before, so it weighs less. It is about the same 50 homes.

**Which time zone.** Nothing was found that fits UTC. On 5 April 2020 the largest rise of the frequency
within 18 minutes starts between 19:54 and 21:24 in 38 of 39 homes. In UTC that would be near 15:19. In the
other home it is the second largest. This is one evening, in the two files from 2020. The other years hang on
it through the grid: its average day in the 18 days before and after each new year fits best when it is
moved by 6 minutes at most, and it doesn't fit at all when moved by five and a half hours. So the grid points
to Indian time. The quietest hours do too, except in the one file above, which fits neither.

**How right the stamps are.** Not very, which matters for prices that change by the hour. On that evening
they were between 55 minutes early and 35 minutes late, and in the middle 8 minutes late. The error isn't
constant either: measured month by month against the home with the most rows, the distance changes by more
than 15 minutes in 14 of 44 homes. In February 2021 the stamps of two homes are 2 hours and 51 minutes apart,
so at least one of them is more than an hour off. The cause isn't known. How far a stamp is from the true
time is known for that one evening only, and not at all for the homes that are kept apart. Nothing is
corrected.

**The seven usable tuning homes seem to be late, one of them by more than an hour.** They were compared with
home-040 through the grid's frequency, week by week over the year. Home-059 is level with it. Home-063 and
home-080 are 5 to 9 minutes later, home-084 9 to 15, home-077 26 to 46 and home-058 19 to 63, and the distance
grows through the year. That is measured. That home-040 is itself about 10 minutes late is only inferred, from
the evening of 5 April 2020. Then home-058 is about an hour and a quarter late in March 2021.

The comparison is [repeated with every home's use moved by an hour](comparison.md#sixth-correction-26-december-2026).
If the inference holds, the true time of all seven lies between their stamps and one hour earlier, except for
home-058 from December on. One hour later leads away from it. Nothing of this is known for the four usable homes
that are kept apart.

**Missing days.** 14 and 15 May and 14, 15, 16 and 19 September 2020 are missing in all 50 homes. In Mathura
nothing comes after 20 February 2021. By the rules as first written none of these 50 homes can be usable,
whichever time the files are in. The days aren't lost in the reading: the source's own daily files lack the
same ones, and have the same sums for all 26,101 days that are there. Within the year, a day of one of these
homes has all of its 480 rows or none. Meters don't only fail at midnight, so the source must have dropped or
completed days itself. How it did that isn't known.

**What stays unknown.** Whether a stamp is the start or the end of its three minutes. The source counts the
row of 00:00 to the day that begins then, and so does the reader.

### How the rows are read

The code is [`meters.py`](../src/batteryornot/meters.py). A value that isn't a number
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

### Days that the source doesn't have

**A day on which no tuning home of a city has a single row is a day that the source doesn't have.** It says
nothing about a home's meter. The code works the list out from the tuning homes of each city:

| City | Days of the year that the source doesn't have |
|---|---|
| Bareilly | 14 and 15 May, and 14, 15, 16 and 19 September 2020 |
| Mathura | The same six, and every day from 21 February 2021 |

- These days are cut out of the calendar before the share of good hours and the gaps are counted. Bad hours
  of the home itself on both sides of such a day are one gap.
- Then they are filled like any other [bad hour](#from-readings-to-hours), from at most 14 days away. If that
  can't be done, the home is dropped. If a home does have good hours on such a day, they are kept.
- They count in the share of filled hours that stands beside each home.
- From 7 March 2021 on, the last day that Mathura's source has is more than 14 days away. So no home there has
  the year, and all 38 are dropped with the reason **"the source ends"**. No other year is taken for them.

This is the [one change](#changes) to the rules. So `batteryornot homes screen` gives every home two verdicts,
one by the rules as first written and one by the changed rules, and both are shown.

## From readings to hours

These rules use nothing but the home's own readings and the list of
[days that the source doesn't have](#days-that-the-source-doesnt-have): no planner, no tariff and no cost.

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

A filled hour carries a little of a later day, so a planner sees a trace of the future in it. Copying the day
before would avoid that, but it would favour a forecast that repeats yesterday. For a home's own gaps at most
10% of a month is filled. The days that the source doesn't have come on top, so it can be up to 16% of May and
22% of September.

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

Added on 26 December 2026, after the screening: one validation home can be used, which is too few to decide
anything. So the learned policy
[isn't part of this release](comparison.md#seventh-correction-26-december-2026), and this home is opened together
with the three test homes, once, at the end. Until then it is kept apart like them.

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

**The time of day isn't exact.** A stamp can be wrong by an hour and more, and the error
[drifts](#looked-at-afterwards). So a home's day may be shifted against the prices and the sun. The later
comparison is therefore repeated with every home's use moved one hour earlier and one hour later. That is only
described, and decides nothing.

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
- **25 December 2026, later.** The readings of the tuning homes were opened, and of no others. What was found
  about the time and the columns stands below what had been written before. The time stays open. No rule
  changed, and no home has been screened.
- **26 December 2026, the time.** The written test was not met, and the time was set by decision: the stamps
  are read as Indian time, as they stand. On 5 April 2020, 38 of 39 tuning homes were within an hour of the
  right time. UTC would be five and a half hours away.
- **26 December 2026, one change to the rules.** By the rules as first written none of the 50 tuning homes can
  be usable, because six days are missing in all of them. We changed this one rule after seeing which days are
  missing in these homes, and before any cost, tariff or planner had touched a real home. **Before the change we
  had seen the gaps of every tuning home, and had looked at eight of them one by one.** Seven of these eight,
  and no other tuning home, had no gap of more than a day but the two that all 50 have. They are the seven that
  the change brings back. So it could be seen which tuning homes would come back, although the changed rules had
  not been run on any home. Of the homes kept apart we had seen no reading and no gap.
  [Days that the source doesn't have](#days-that-the-source-doesnt-have) are now cut out, filled, and counted as
  filled. Everything else stays: 45 minutes, 90%, 24 hours, 14 days, the year, the salt, the shares, and 30
  homes for intervals. There will be no second change, whatever comes out.
- **26 December 2026, Mathura.** This page said that the data holds the year in full. That was wrong. In
  Mathura the rows end on 20 February 2021, so no home there can be used.
- **26 December 2026, the screening.** All 84 homes were judged once the change above was public. By the rules as
  first written no home can be used, and by the changed rules 11 can, [all in Bareilly](data-profile.md). No rule
  changed after that.
- **26 December 2026, after an independent review of the screening.** No rule and no verdict changed. The entry on
  the one change to the rules used to say that nobody had counted how many homes it brings back. That was
  misleading, so it now says what we had seen of the gaps. We had also seen the clocks of those seven homes, how
  often their supply was off, and of three of them the highest values of three minutes, but not what any of them
  uses in a month. New on this page are the warnings about the files and the report, the comparison of the sums,
  the files that are missing, that a day is there whole or not at all, how late the seven seem to be, and that
  the validation home is opened together with the test homes.
