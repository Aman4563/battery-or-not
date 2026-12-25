# The one sentence

`answer()` in [`answer.py`](../src/batteryornot/answer.py) says whether a home battery pays: yes, no, or
it depends. It is not financial advice.

## What a battery costs and saves

- **Cost.** The price for each kWh of capacity as sellers state it, times the capacity, spread over the years that it
  lasts. With interest this is the usual annuity, the same payment each year.
- **Life.** Its years, or the time it takes to use up its full charges and discharges, whichever ends
  first. One full cycle is the capacity given out once.
- **Saving.** The yearly cost without a battery less the yearly cost with one. The cost is the bills and
  the car's missed energy, with no charge for wear, so that the battery is not paid for twice. A battery
  that stays idle saves nothing and still costs its price.
- **Which run.** Every rule or planner that was tried counts, and at each price and life the one that is
  kindest to the battery is taken. The cheapest option without a battery is taken too. Changing when the
  car charges is one of them.

A battery pays if it saves more than it costs. A tie does not pay.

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
capacity, though some claim their cycles at 80% or 90% of it. So for this range a "no" is safe, and a
sentence that says a battery can pay names both.

The size is the one that was run, and every sentence names it. Another size can give another answer.

**Your own offer** can take the place of the range: a price in rupees, a size in kWh and a warranty in
years. The sentence then speaks of that offer over its warranty. Cycles and interest keep their ranges.
Where it does not pay, the sentence says how long it would have to last, counting the most cycles, or that
those charges would be used up first.
An offer outside Rs 2,000 to Rs 2,00,000 per kWh, or with a warranty above 25 years, is refused. A "no"
about your own offer holds for its warranty only.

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
be. A battery that saves nothing has no margin to give, and its "no" stands.

**Unknown** means that the bill leaves out something that could change the answer, or that the solar
rules are in dispute and only one set of them could be run, as for net billing in Kerala. A dispute needs
a margin of 2, and so does a missing item, but one:

- **The fuel surcharge** needs 1.25. It is missing in all three states, because it changes from month to
  month. It was tried on made-up days of meter readings, with a year of bills:
  - Without solar, and where units cancel one for one, a surcharge does not help a battery, or helps too
    little to turn an answer. It makes what the battery loses dearer.
  - With Kerala's 2025 net metering it made a saving at most 1.06 times as large, at Rs 0.19 a unit. In
    Bihar, if left-over units cancel off-peak use alone, at most 1.12 times, at Rs 1.00 a unit.
  - Kerala's net billing is the narrow case, because its buying and selling prices can be close. There
    1.25 holds for a surcharge of up to Rs 0.38 a unit, at the range's lowest price for each charge. A
    larger surcharge, or an offer that is cheaper for each charge, would need a wider margin.

An item counts only for the homes that its text is about. The sentence names the items that could turn
the answer. The others belong in the list beside it.

**It depends** names everything that can decide it: the price, the years, the cycles, the interest rate
and the way the solar rules are read. These are checked at each whole year of the range.

Where the price decides, the sentence gives turning points at the shortest and the longest lifetime: the
price below which a battery can pay. They are for the most cycles, the least interest and the reading
kindest to a battery, so "only below" holds for all the others. Where readings differ, the points for
the one that helps a battery least follow. Where a turning point is above the highest price looked at, the sentence says that the
battery can pay at every price looked at.

The sentence also names what charging the car at another time saves with no battery, from Rs 500 a year.

## Which way the assumptions lean

| Assumption | Favours a battery? |
|---|---|
| At each price the run that saves most for its cost is chosen with hindsight | Yes. So a "no" is strong, and a "yes" only says that it can pay |
| The ends of the ranges join values that no one offer has | Both ways: it is harder to get a "yes" or a "no" |
| Cycles are counted on what the battery gives, not on what goes into it | Slightly yes |
| Nothing is added for fitting, an inverter, freight, repair or disposal | Yes |
| The whole nominal capacity is taken as usable | Yes |
| A battery holds as much at the end of its life as at the start | Yes |
| Light during a power cut is not counted, a common reason to buy a battery | No |
| Gross metering in Kerala is not worked out. See the [tariff notes](TARIFFS.md) | No |
| The price does not rise with prices in general, and nor do tariffs | Unclear |

The limits of the [simulator](simulator.md) apply too.
