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

A battery must not look better because of a guess. No single way to read the rules is the cautious one:
the reading that is worse for a battery in one home can be better for it in another. So an answer has to
hold under **every** reading that `ways()` lists for the home, or it is "it depends".

One bill on its own uses one reading, and says which. That is only an example.

| Open point | Readings |
|---|---|
| Which hours left-over solar units cancel first: Bihar's any-hour rule, Maharashtra, and Kerala's 2025 rules within each part of the day | The dearest, or the cheapest |
| Bihar: whether solar units can cancel use outside the off-peak hours | No, or yes |
| Kerala: which solar rules apply | The 2025 rules, or the 2020 rules. A home that one of them has no place for gets no answer |
| Kerala, 2020 rules: what unused units earn on 31 March | The last rate found, Rs 3.26 for 2024-25, or nothing |
| Kerala, 2025 rules: whether the 2% banking charge is taken in March, just before the year-end payment | No, or yes |
| Maharashtra, load above 10 kW: whether the grid support charge has started | Yes, or not yet, with 12% of exports kept until then |
| Maharashtra: what the 12% is taken from. The order says "from the energy injected into the grid" | Every unit sent out, or only what is left after use in the same part of the day |

Net billing is a scheme that a home chooses. It is not a reading of net metering.

An example from Maharashtra: a home has 150 units banked and uses 50 in the solar hours, 200 in the
evening and 150 at night. A battery moves 60 evening units to 66 in the solar hours. The month then costs
Rs 21.23 more if the dearest hours are cancelled first, and Rs 86.30 more if the cheapest are.

## Our other assumptions

| Assumption | Favours a battery? |
|---|---|
| Bihar's subsidy is not counted, because its 2026-27 terms were not found. If it is still paid, a saved unit is worth less | Yes |
| Bihar's duty is not counted. With it, a saved unit is worth more | No |
| No bill has the fuel surcharge. The [answer](answer.md) is worked out without it and at the highest one found | A bill alone does, a little, without solar and where units cancel one for one: the home would pay the surcharge on what the battery loses. It does not under Kerala's 2025 rules, and in Bihar if left-over units cancel off-peak use alone |
| Rebates for paying early or online are not counted | Slightly yes |
| Bihar's unused units lapse on 31 March, as the rule says. A draft would pay for them | Yes, if the draft passes |
| Energy lost in a battery counts as use, for Kerala's fixed charge | No |
| Kerala: time-of-day prices apply in each month that is billed for more than 250 units, if the home is on them. The supplier looks at six months to put a home on them | Unclear |
| Kerala: every bill is for one month. Homes without solar are billed every two months | Unclear |
| A slab counts watt-hours. A meter may drop the part unit | Unclear, and small |
| Peak demand is the average over one step, so short peaks are missed. This matters in Bihar | Unclear |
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

- Further [cases](../tests/fixtures/year) worked by hand for reading the meter, carrying a bank into the
  next month and settling it on 31 March

No hand-worked case covers these:

- A grid support charge that starts part way through a year, or a year that crosses a change of tariff
- A two-month bill in Kerala, and the other items that a tariff file lists as left out
- A whole year of twelve months, or a year that crosses December
- Which homes a solar scheme refuses, by start date, plant size and load, and which readings `ways()`
  lists. Python tests check these, and the random cases below check that TypeScript agrees

The hand-worked bills were not compared with bills from the suppliers.

## In the browser

[`web/src/engine`](../web/src/engine) holds the tariff reader, the meter, the bill, the simulator, the
simple rules, the year and the [answer](answer.md) in TypeScript. It reads the same files as Python.
Energy and money are whole numbers. Where a product can pass 2^53 it is worked out as a BigInt, and a
total that can't be held exactly is refused.

```sh
cd web && npm ci && npm run check && npm test
```

The tests run the same hand-worked cases in TypeScript. They also give both engines random made-up
cases and compare them to the paisa and the watt-hour: over 10,000 months under every tariff, scheme and
reading, over 200 days of the simulator with each rule, and the whole years of over 200 homes. 5,000
random inputs give the same answer to the letter. This shows that the two agree. It does not show that a
bill or an answer is right, since both can share one mistake.

An answer for one home, one tariff and one battery size works out up to 41 runs of a year, under every
reading of the solar rules. `node speed/yearly.ts` measures how long that takes in a worker, on made-up
homes. On three of GitHub's machines (AMD EPYC 7763 and 9V74, and Arm Neoverse-N2), with every processor
shared between four programs, it took 0.7 to 2 seconds the first time and 0.4 to 1.4 seconds after that,
with steps of an hour. With half-hour steps it took 1.1 to 3.3 and 0.7 to 2.5 seconds.
