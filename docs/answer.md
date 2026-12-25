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

The range comes from [what sellers ask](../src/batteryornot/what_sellers_ask.json): ten public web offers
from eight sellers in India, each with its link and the date it was read. It is not a recommendation of
any seller or battery. The ends are worked out from that file by [code](../src/batteryornot/offers.py).

| | From | To | Where it comes from |
|---|---|---|---|
| Price per kWh | Rs 13,086 | Rs 22,070 | The lowest and highest offer with tax included. The three offers without tax lie inside this once 18% GST is added |
| Years | 5 | 15 | Five is the warranty of every seller who states one on its own page. Fifteen is our assumption, in the battery's favour: 6,000 claimed cycles at one a day would be 16 years, and no seller promises that |
| Full cycles | 3,000 | 6,000 | Claimed on the sellers' own pages. No seller warrants them |
| Interest | 0% | 8.65% | The benchmark rate of [State Bank of India](https://sbi.bank.in/web/interest-rates/interest-rates), which its home loans follow, from 15 December 2026 |

The two marketplace listings stay in the file but not in the ends for years and cycles: the reseller
types the terms and the page shows no date. They claim 1 and 10 years, and 2,000 cycles.

Two things favour the battery. The price is for the battery alone, as no offer names installation or an
inverter as included. And it is for each nominal kWh, because no seller states how much can be used.
So a "no" is safe, and a sentence that says a battery can pay names both.

**Your own offer** can take the place of the range: one price and one warranty. The sentence then speaks
of that offer over its warranty. Cycles and interest keep their ranges.

A higher price or interest only raises the cost, and more years or cycles only lower it. So the ends of
the ranges show everything that can happen between them. They also join values that no single offer has,
such as the lowest price with the longest life.

## When it says what

| The figures | Nothing is unknown | Something is unknown |
|---|---|---|
| Pays at every point of the range, under every reading | Yes | Yes if the margin is 2 or more, else it depends |
| Pays at no point, under no reading | No | No if the margin is 2 or more, else it depends |
| Anything else | It depends | It depends |

**Unknown** means that the bill leaves out something that could change the answer, or that the solar
rules are in dispute and only one set of them could be run, as for net billing in Kerala. An item counts
only for the homes that its text is about. It is always named.

**The margin** is taken where the range is closest to the other answer. For a "no" it is how many times
as much the battery would have to save to pay. For a "yes" it is how many times smaller the saving could
be. A battery that saves nothing has no margin to give, and its "no" stands, with what is missing named.

When the figures themselves depend, the sentence gives turning points at the shortest and the longest
lifetime: the price below which a battery can pay. It is worked out for the most cycles, the least
interest and the reading kindest to a battery, so "only below" holds for all the others. Below that price
it may still not pay, and the sentence then says what else it depends on. Where that
price is above the highest one looked at, the sentence says that it can pay at every price looked at.

## Which way the assumptions lean

| Assumption | Favours a battery? |
|---|---|
| At each price the run that saves most for its cost is chosen with hindsight | Yes. So a "no" is strong, and a "yes" only says that it can pay |
| The ends of the ranges join values that no one offer has | Both ways: it is harder to get a "yes" or a "no" |
| Cycles are counted on what the battery gives, not on what goes into it | Slightly yes |
| Nothing is added for fitting, an inverter, freight, repair or disposal | Yes |
| The whole nominal capacity is taken as usable | Yes |
| A battery holds as much at the end of its life as at the start | Yes |
| The price does not rise with prices in general, and nor do tariffs | Unclear |

The limits of the [simulator](simulator.md) apply too.
