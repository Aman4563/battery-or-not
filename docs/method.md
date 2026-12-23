# How a bill is worked out

`bill()` in [`bill.py`](../src/batteryornot/bill.py) prices one calendar month from meter readings. It
never looks ahead and never optimises. Every line of a bill names the document it comes from.

## Amounts

- Energy is in whole watt-hours, rates in ten-thousandths of a rupee, and money in whole paise.
- Each line is rounded to the nearest paisa, and a half goes away from zero.
- A slab counts watt-hours, so 250.5 units is above 250. Real meters may drop the part unit.

## Order of work

1. **Check the home.** Each solar scheme has a start date and limits on plant and load. A home outside
   them is refused with the reason.
2. **Read the meter.** The month must be complete: a gap or overlap in the steps is an error. A step
   that crosses a change of price is split by time. The peak is the highest average over one step, so
   hourly data understates it.
3. **Net solar units,** if the home is on net metering. Exports first cancel imports in the same part of
   the day. What is left, with units from earlier bills, is used by the rule of the scheme.
4. **Price the units** left to bill, by slab and then by time of day.
5. **Add** charges per unit, the fixed or demand charge, meter rents, electricity duty and, above 10 kW,
   the grid support charge.
6. **Take off** what exported units earned, or surplus units used to pay the charges.
7. **Carry forward** unused units or credit. Both are settled after the March bill.

In Kerala, a home with solar pays the fixed charge for everything it uses: units taken in, plus units
made, less units sent out. The bill is refused if the units made are not given. The home can choose a
charge on its connected load instead.

## Where the documents leave a choice

A battery must not look better because of a guess. So where a document can be read in more than one way,
the default is the reading that is worse for a battery, and the other is a setting. `ways()` lists every
reading that could change a home's bill. An answer has to hold for all of them, or it is "it depends".

| Open point | Default | Other setting | The default favours a battery? |
|---|---|---|---|
| Which hours left-over solar units cancel first (Bihar's any-hour reading, Maharashtra, Kerala's 2025 rules within each part of the day) | The dearest | The cheapest | No |
| Kerala, 2020 rules: what unused units earn on 31 March | The last rate found, Rs 3.26 for 2024-25 | Nothing | No |
| Maharashtra, load above 10 kW: whether the grid support charge has started | It has | Not yet, and 12% of exports are kept | No. The charge is on units made, which a battery doesn't change |
| Bihar: whether solar units can cancel use outside the off-peak hours | None. Both readings are always worked out | | The off-peak reading favours it strongly |
| Kerala: which solar rules apply | None. Both sets are always worked out | | It depends on the home |

## Our other assumptions

| Assumption | Favours a battery? |
|---|---|
| Bihar's subsidy is not counted, because its 2026-27 terms were not found. If it is still paid, a saved unit is worth less | Yes |
| Bihar's duty is not counted. With it, a saved unit is worth more | No |
| Fuel surcharges are not counted. They are usually an extra cost on each unit | Usually no |
| Rebates for paying early or online are not counted | Slightly yes |
| Bihar's unused units lapse on 31 March, as the rule says. A draft would pay for them | Yes, if the draft passes |
| Energy lost in a battery counts as use, for Kerala's fixed charge | No |
| Kerala, 2025 rules: the 2% banking charge is not taken in March, because the year-end payment comes first | No |
| Kerala: time-of-day prices apply in each month that is billed for more than 250 units, if the home is on them. The supplier looks at six months to put a home on them | Unclear |
| Kerala: every bill is for one month. Homes without solar are billed every two months | Unclear |
| A slab counts watt-hours. A meter may drop the part unit | Unclear, and small |
| Peak demand is the average over one step, so short peaks are missed. This matters in Bihar | Unclear |
| Maharashtra: the 12% is taken from every plant. Plants from before 30 March 2020 are exempt | Yes, for those homes only |
| Maharashtra: no duty is added to the grid support charge | No effect |
| Kerala: part of a kW counts as a whole one in the charge on connected load | No effect |

A bill also lists what the tariff file leaves out for that home, whether each gap could change the
answer, and whether the solar rule is disputed or unclear. See the [tariff notes](TARIFFS.md).

Months in which the clocks change are not handled. India has none, so this must be added before any
tariff from a country that has them.

This is not financial advice.

## Checks

- Bills worked out by hand from the official text, nearly all before the code was written, with the
  working shown: [`tests/fixtures/bills`](../tests/fixtures/bills)
- On random homes: using more never lowers a bill, units are never created, and splitting the steps
  changes nothing

The hand-worked bills were not compared with bills from the suppliers.
