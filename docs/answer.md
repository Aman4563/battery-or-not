# The one sentence

`answer()` in [`answer.py`](../src/batteryornot/answer.py) says whether a home battery pays: yes, no, or
it depends. It takes the yearly costs that [`yearly.py`](../src/batteryornot/yearly.py) works out for one
home, one battery and one tariff. Both are written in [TypeScript](../web/src/engine) too, and give the
same answer there, to the letter. It is not financial advice.

## What a battery costs and saves

- **Cost.** The price for each kWh of capacity as sellers state it, times the capacity, spread over the
  years that it lasts. With interest this is the usual annuity, the same payment each year, in whole paise.
- **Life.** Its years, or the time it takes to use up its full charges and discharges, whichever ends
  first. One full cycle is the capacity given out once.
- **Saving.** The yearly cost without a battery less the yearly cost with one. The cost is the bills and
  the car's missed energy, with no charge for wear, so that the battery is not paid for twice. A battery
  that stays idle saves nothing and still costs its price.
- **Which run.** Every run of the list below counts, and at each price and life the one that is kindest to
  the battery is taken. The cheapest option without a battery is taken too. Changing when the car charges
  is one of them. In Bihar every run is billed on [the contract that fits](#the-contract-that-fits) the
  home without a battery.
- **Power cuts.** Filling a battery costs something, and what it gives in a cut takes nothing off a bill,
  since a home without one uses nothing then. So it is counted as a cost, and having light is given no
  price. If the year has cuts, the sentence says so.

A battery pays if it saves more than it costs. A tie does not pay, unless the battery costs nothing.

## The runs

A year goes from 1 April to 31 March, since solar units are settled on 31 March. Its cost is the bills,
with that settlement, and Rs 25 for each kWh that the car missed, which is our assumption. It is worked
out under every [reading of the solar rules](method.md), for each of these:

**Without a battery,** 9 runs: doing nothing. The car waits from 17:00 to 22:00, 23:00, midnight or 2:00.
It charges evenly until it leaves. It waits until 23:00, and the home's draw from the grid is held under
2, 3 or 4 kW. The car charges at up to 3.3 kW, as from a socket for 15 A.

**With a battery,** 33 runs of the [simple rules](simulator.md):

| Rule | Settings | Runs |
|---|---|---|
| Store spare sun | The car charges at once, waits until 22:00, 23:00 or midnight, or charges evenly | 5 |
| Save the battery for the evening | The first four sets of hours below. Bihar's also with the draw held under 2, 3 or 4 kW | 7 |
| Export in the evening | The first four sets of hours | 4 |
| Fill from the grid when cheap | All five sets of hours. Bihar's first set also with the draw held under 2, 3 or 4 kW. Those of Kerala's solar rules also filled to 50% or 25%, to leave room for the sun. Those of Kerala's prices also only while the month is on its way to more than 250 units | 11 |
| Fill when cheap, export at peak | The first four sets of hours | 4 |
| Watch the month's units | Both sets of hours of Kerala, for 250 units taken less units sent | 2 |

| Hours of | The battery serves | It fills from the grid | The car waits until |
|---|---|---|---|
| Kerala's prices | 18:00 to 22:00 | 6:00 to 18:00 | 22:00 |
| Kerala's 2025 solar rules | 18:00 to midnight | 6:00 to 18:00 | midnight |
| Bihar | 17:00 to 23:00 | 9:00 to 17:00 | 23:00 |
| Maharashtra | 17:00 to 6:00 | 9:00 to 17:00 | It does not wait |
| Bihar, until the battery is empty | 17:00 to 9:00 | 9:00 to 17:00 | 23:00 |

The list was chosen from the tariff files: from the hours at which a price or a solar rule changes,
Bihar's charge on the highest draw of the month, and Kerala's limit of 250 units a month. It was fixed
before any cost was worked out for a real home. Bihar's last set was added after a check on made-up homes:
its night costs less than its evening and more than its day. No tariff here is cheapest at night, so no run
fills the battery then. Every way to charge the car that goes with a battery is also in the list without
one, so the battery gets no credit for what the car does alone. Every home goes through the whole list,
whatever its state. Without a solar scheme, the rules that sell to the grid are left out.

**Beside a "yes":** the run is picked after the year is known, and a battery in a home can't do that. So a
"yes" says that a battery can pay, if it is run in the way that suited that year. The answer holds a text
on this for a page to show beside "can pay". **Beside a "no":** it is about these runs. Another way to run
the battery could save more.

## The contract that fits

Bihar charges homes for demand: Rs 80 a month for each kW, and part of a kW counts as a whole one. If a
month draws more than 105% of the contract, all that is above the contract costs twice as much. Both are
in the [order for 2026-27](https://sbpdcl.co.in/Tariff_Regulation_PDF/388/K.%204420/TARIFF%20SCHEDULE.PDF),
on pages 67 and 74 of the file. A battery can end that second charge. So can a bigger contract, for a
small fee. So the contract comes before the battery:

1. We take the home without a battery, run in the cheapest way of the list. Its car may wait, or charge
   slowly.
2. If it still pays the second charge in some month, we look at one more contract: the smallest whole kW
   that ends this charge all year.
3. If the home without a battery is cheaper on it, under every reading of the solar rules, every run is
   billed on that contract, with a battery and without one. The sentence says so, and gives both yearly
   bills.

This leaves out:

- **The fee,** Rs 75 for an application on one phase and Rs 200 on three (page 94), and a deposit. Homes
  whose meter is not prepaid pay a security deposit (page 97), so a bigger contract may need a bigger one.
  We found no amount for it.
- **Other contracts.** One in between can cost less still. A battery that would allow a smaller contract
  gets no credit for that.
- **More phases.** One phase is given for up to 7 kW (page 64). A home on one phase that needs more is
  billed on its own contract, and there a battery does get credit for ending the second charge.
- **Short peaks.** The draw is the highest average over one step, an hour or half an hour. A meter can
  show more.

## The range

The range comes from [what sellers ask](../src/batteryornot/what_sellers_ask.json): eleven public web
offers from eight sellers in India, each with its link and the date it was read. It is not a
recommendation of any seller or battery. The ends are worked out from that file by
[code](../src/batteryornot/offers.py).

| | From | To | Where it comes from |
|---|---|---|---|
| Price per kWh | Rs 12,500 | Rs 22,070 | The lowest and highest offer with tax included. The three offers without tax lie inside this once 18% GST is added |
| Years | 5 | 15 | Five is the shortest standard warranty of a seller that states one on its own page. One of them also sells 8 years for 20% more, and 6 months for less. Fifteen is our assumption, in the battery's favour: 6,000 claimed cycles at one a day would be 16 years, and no seller promises that |
| Full cycles | 2,400 | 6,000 | Claimed on the sellers' own pages, and not warranted. Where a page names a depth, the claim counts as cycles times depth: 3,000 at 80% is 2,400. Where it names none, the claim is taken as full cycles |
| Interest | 0% | 8.65% | The benchmark rate of [State Bank of India](https://sbi.bank.in/web/interest-rates/interest-rates), which its home loans follow, from 15 December 2026 |

The two marketplace listings stay in the file but not in the ends for years and cycles: the reseller
types the terms and the page shows no date. They claim 1 and 10 years, and 2,000 cycles.

Two things favour the battery. The price is for the battery alone, as no offer names installation or an
inverter as included. And all of the nominal capacity is taken as usable: no seller states a usable
capacity, though some claim their cycles at 80% or 90% of it. A sentence that says a battery can pay names
both.

The size is the one that was run, and every sentence names it. Another size can give another answer.

**Your own offer** can take the place of the range: a price in rupees, a size in kWh and a warranty in
years. The sentence then speaks of that offer over its warranty. Cycles and interest keep their ranges.
Where it does not pay, the sentence says how long it would have to last, counting the most cycles, or that
those charges would be used up first. An offer outside Rs 2,000 to Rs 2,00,000 per kWh, or with a warranty
above 25 years, is refused. A "no" about your own offer holds for its warranty only.

A higher price or interest only raises the cost, and more years or cycles only lower it. So the ends of
the ranges settle whether it is yes, no or neither. They also join values that no single offer has,
such as the lowest price with the longest life.

## When it says what

| The figures | Nothing is unknown | Something is unknown |
|---|---|---|
| Pays at every point of the range, under every reading | Yes | Yes if the margin is kept, else it depends |
| Pays at no point, under no reading | No | No if the margin is kept, else it depends |
| Anything else | It depends | It depends |

**The margin** is taken where the range is closest to the other answer. For a "no" it is how many times
as much the battery would have to save to pay. For a "yes" it is how many times smaller the saving could
be. A battery that saves nothing has no margin to give, and its "no" stands. The sentence tells the margin
of the bill as it is.

**Unknown** means that the bill leaves out something that could change the answer, or that the solar
rules are in dispute and only one set of them could be run, as for net billing in Kerala. Both need a
margin of 2. The fuel surcharge is worked out instead, as said below.

An item counts only for the homes that its text is about. The sentence names the items that could turn
the answer. The others belong in the list beside it.

**It depends** names everything that can decide it: the fuel surcharge, the price, the years, the cycles,
the interest rate and the way the solar rules are read. These are checked at each whole year of the range.

Where the price decides, the sentence gives turning points at the shortest and the longest lifetime: the
price below which a battery can pay, for the whole battery and for each kWh of its size, both rounded up to
the next hundred rupees. They are for the bill as it is, the most cycles, the least interest and the
reading kindest to a battery, so "only below" holds for all the others. Where readings differ, the points
for the one that helps a battery least follow. Where a turning point is above the highest price looked at,
the sentence says that the battery can pay at every price looked at.

The sentence also names what charging the car at another time saves with no battery, from Rs 500 a year.

## The fuel surcharge

No bill here has it, in any of the three states, because it changes from month to month. So an answer is
worked out twice: without it, and at the highest one that we found in an official text.

| State | Highest surcharge | Charged | Duty on it |
|---|---|---|---|
| Kerala | Rs 0.50 a unit | 20 August 2008 to 28 February 2009, above 80 units a month | None |
| Bihar | Rs 1.18 a unit | June 2011 | None added, as we found no text on it |
| Maharashtra | Rs 2.35 a unit | July to November 2022, above 500 units a month | 16% |

The [tariff files](../src/batteryornot/tariffs) name the document and the page of each. For Maharashtra we
searched the 138 approvals that we found on the regulator's site, for months from 2006 to March 2026. A
higher surcharge may exist that we did not find.

- It is charged on the units billed in the year, with a battery and without one. A battery loses some of
  what it stores, so without solar it never gains from a surcharge.
- A "no" has to stand where the battery is compared with each option at the end that is better for it, and
  a "yes" at the end that is worse for it. Then it holds for every rate in between, as long as the rate is
  the same all year. One that changes from month to month was not worked out.
- **What the sentence says without a word on the surcharge holds for the bill as it is:** each price, how
  long an offer would have to last, and how much more or less a battery would have to save.
- It names the surcharge, and says what holds without it and at the highest one, in three cases: the ends
  give different answers or different prices; they agree, and an option that is cheaper in between could
  still turn it; or something else is unknown, and only the surcharge brings the other answer close.
- A price that would be higher only at a rate in between is not said.
- One rate is taken for every unit, though the text for Kerala spares homes that use little and the one
  for Maharashtra charges less in the lower slabs.
- Refunds are not worked out. Kerala's supplier [says](https://kseb.in/articledetail/eyJpdiI6IkRIVFp1YTVwU3BlUjNLOE5kWkJ1NFE9PSIsInZhbHVlIjoiYW1TRGt3RjBhcjJUcnc2TCs5Z2pxUT09IiwibWFjIjoiM2RhOWI1YmNiZjUyZTgxYzIzYjVlODMxNjgxNTZkMDNkZDM0NzlhNTkyZmFkOWRhOTEzNWI2NWNlMzA4MDVhNSIsInRhZyI6IiJ9)
  that it may recover the surcharge or refund it each month. Bihar's suppliers told their regulator that
  it came out below zero in every month of 2024-25
  ([order of 17 July 2025](https://berc.co.in/images/pdf/Other-Order/FO_CN__26_of_2025_FPPAS_17_july_2025.pdf), page 2) and of
  2025-26, when they charged none
  ([order of 24 June 2026](https://berc.co.in/images/pdf/daily-orders/2026/DO_CN_28_of_2026_dt_24_June_2026.pdf), pages 2 to 4).

## Which way the assumptions lean

| Assumption | Favours a battery? |
|---|---|
| At each price the run that saves most for its cost is chosen with hindsight | Yes. So a "yes" only says that it can pay |
| Only the runs in the list are tried | No |
| The ends of the ranges join values that no one offer has | Both ways: it is harder to get a "yes" or a "no" |
| Cycles are counted on what the battery gives, not on what goes into it | Slightly yes |
| Nothing is added for fitting, an inverter, freight, repair or disposal | Yes |
| The whole nominal capacity is taken as usable | Yes |
| A battery holds as much at the end of its life as at the start | Yes |
| What a battery gives in a power cut is counted as a cost, and light then, a common reason to buy one, has no price | No |
| In Bihar a battery that would allow a smaller contract gets no credit for it | No |
| Gross metering in Kerala is not worked out. See the [tariff notes](TARIFFS.md) | No |
| The price does not rise with prices in general, and nor do tariffs | Unclear |

The limits of the [simulator](simulator.md) apply too.
