# Real homes: what the data holds

**By [the rules](real-homes.md) as first written, no real home can be used. After one change to them, 11 of 84
can,** all in Bareilly. No tariff, battery or planner has touched a real home yet. `batteryornot homes screen`
makes the tables on this page from the files. They are from 26 December 2026.

**Where the files come from.** [CEEW's smart meters in Mathura and Bareilly](https://doi.org/10.7910/DVN/GOCHJH).
The official archive is closed until January 2027, so they are [a copy](real-homes.md#the-data) with the same
sums as the originals. **Until the archive itself has confirmed that, nothing on this page is a result.**

**It is a Covid year,** April 2020 to March 2021. People were at home more, so use may differ from other years.

## How many homes can be used

By the rules as first written:

| | Bareilly tuning | Bareilly validation | Bareilly test | Mathura tuning | Mathura validation | Mathura test | All |
|---|---|---|---|---|---|---|---|
| Homes | 28 | 9 | 9 | 22 | 8 | 8 | 84 |
| **Can be used** | 0 | 0 | 0 | 0 | 0 | 0 | **0** |
| No: a gap of more than a day | 28 | 9 | 9 | 22 | 8 | 8 | 84 |
| No: too few good hours in a month | 28 | 9 | 9 | 22 | 8 | 8 | 84 |
| No: a month without any use: a dead meter, or an empty home | 1 | 0 | 0 | 0 | 0 | 0 | 1 |

By the changed rules, in which
[days that the source doesn't have](real-homes.md#days-that-the-source-doesnt-have) don't count against a home:

| | Bareilly tuning | Bareilly validation | Bareilly test | Mathura tuning | Mathura validation | Mathura test | All |
|---|---|---|---|---|---|---|---|
| Homes | 28 | 9 | 9 | 22 | 8 | 8 | 84 |
| **Can be used** | 7 | 1 | 3 | 0 | 0 | 0 | **11** |
| No: a gap of more than a day | 21 | 8 | 6 | 21 | 8 | 8 | 72 |
| No: too few good hours in a month | 19 | 8 | 6 | 20 | 8 | 8 | 69 |
| No: a month without any use: a dead meter, or an empty home | 1 | 0 | 0 | 0 | 0 | 0 | 1 |
| No: the source ends | 0 | 0 | 0 | 22 | 8 | 8 | 38 |

A home is counted under every reason found for it. A month without use is only looked for if enough of its hours
are good, and an hour that can't be filled only if nothing else is wrong. So more homes have these faults than
the table shows. Of the validation and test homes, the program shows and stores only the verdict and the reasons.

**The main reason is whole days without a row.** In all 50 tuning homes the source's own daily files lack the
same days, and a day has all of its 480 rows or none. So the source dropped or completed days itself. Of the 21
tuning homes that were dropped in Bareilly, 12 have no row in the last 24 days of the year or longer, and one of
these has none in the whole year. In the other nine the longest gap is two to eight days, and in four of them it
is two. In Mathura the source ends on 20 February 2021, so no home there has the year. 37 of the 38 have a long
gap before that as well. A home without use for a month may have been empty, which can happen in a Covid year.

**With fewer than 30 usable homes, each is reported as a case study,** without intervals. Kept apart until the end
are home-002 (validation) and home-025, home-028 and home-038 (test).

## The seven tuning homes that can be used

One unit is 1 kWh. At each line between two bands, a rate or a fixed charge changes in at least one of the
[three tariffs](TARIFFS.md).

| Units in a month | Months of these homes |
|---|---|
| up to 50 | 2 |
| 50 to 100 | 5 |
| 100 to 250 | 37 |
| 250 to 300 | 6 |
| 300 to 500 | 23 |
| over 500 | 11 |

| Home | Units in the year | Units in a month | Most in an hour, kWh | Hours filled | From at most, days | Hours off, as recorded | Hours counted as a cut | Hours without a record, counted as on |
|---|---|---|---|---|---|---|---|---|
| home-040 | 2,918 | 103 to 388 | 0.9 | 1.6% | 4 | 140.6 | 94 | 144.0 |
| home-058 | 1,976 | 86 to 247 | 0.9 | 2.2% | 4 | 148.1 | 107 | 192.0 |
| home-059 | 5,926 | 225 to 922 | 4.2 | 1.6% | 3 | 198.2 | 134 | 144.0 |
| home-063 | 3,156 | 39 to 1,020 | 4.4 | 4.1% | 3 | 315.1 | 187 | 360.0 |
| home-077 | 2,947 | 169 to 338 | 3.3 | 1.6% | 4 | 229.8 | 143 | 144.0 |
| home-080 | 3,494 | 105 to 563 | 2.6 | 2.2% | 3 | 323.6 | 190 | 192.0 |
| home-084 | 5,508 | 368 to 650 | 4.3 | 3.3% | 3 | 279.9 | 205 | 288.0 |

- **Hours filled** are whole days without a row. In each home, 144 of them are the source's six missing days.
- **Power cuts:** the supply was off for 140 to 324 hours of the year, as recorded. An hour counts as a cut if it
  was off for more than half of it. Hours without a record count as on, so there may have been more cuts.
- **Most in an hour** is the use of a whole hour. For a few minutes a home may have drawn more than that.
- **Home-063** goes from 1 or 2 units a day to over 50 around 10 January 2021. The files don't say why.

## What can't be known

- **The exact time of day.** The stamps of these seven [seem to be late](real-homes.md#looked-at-afterwards), and
  those of home-058 by more than an hour from December on.
- **Why rows are missing.** It can be a power cut, the meter or its connection.
- **What kind of home it is.** The files don't hold the connected load, the appliances or the bill.
- **Whether the source cut off high values.** No row of a tuning home is above 0.300 units in three minutes (6 kW).
- **How other homes would do.** The homes that are left are those whose meters kept working, in one city in Uttar
  Pradesh. None of the three tariffs is from there. Where the city's dropped tuning homes have rows, they use less:
  the middle one 3.6 units a day against 8.3 from January to March, and 7.5 against 9.4 from April to June.
