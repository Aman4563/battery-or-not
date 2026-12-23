# How a bill is worked out

`bill()` in [`bill.py`](../src/batteryornot/bill.py) prices one calendar month from meter readings. It
never looks ahead and never optimises. Every line of a bill names the document it comes from.

## Amounts

- Energy is in whole watt-hours, rates in ten-thousandths of a rupee, and money in whole paise.
- Each line is rounded to the nearest paisa, and a half goes away from zero.
- A slab counts watt-hours, so 250.5 units is above 250. Real meters may drop the part unit.

## Order of work

1. **Read the meter.** The month must be complete: a gap or overlap in the steps is an error. A step
   that crosses a change of price is split by time. The peak is the highest average over one step, so
   hourly data understates it.
2. **Net solar units,** if the home is on net metering. Exports first cancel imports in the same part of
   the day. What is left, with units from earlier bills, is used by the rule of the scheme.
3. **Price the units** left to bill, by slab and then by time of day.
4. **Add** charges per unit, the fixed or demand charge, meter rents and electricity duty.
5. **Take off** what exported units earned, or surplus units used to pay the charges.
6. **Carry forward** unused units or credit. Both are settled after the March bill.

## Our assumptions

The documents don't settle these points. Each one is a choice made here:

- **Kerala:** for a home with solar, the units billed set the slab and the fixed charge.
- **Kerala, 2025 rules:** solar units are netted by one set of hours and time-of-day prices use another.
  Units left to bill are shared over the time-of-day hours in proportion to use.
- **Kerala, 2025 rules:** surplus units are paid at the rate for homes that are new to solar.
- **Maharashtra:** left-over solar units first cancel night use, then evening use, and use in the solar
  hours last.
- **Bihar:** the solar rule can be read two ways, and each reading is its own scheme. In the any-hour
  reading, left-over units cancel off-peak use first and peak use last.
- **Year end:** where the rate for unused units was not found, they count as worth nothing, and the bill
  says so.

A bill also lists what the tariff file leaves out, such as fuel surcharges and Bihar's subsidy, and
whether the solar rule used is disputed or unclear. See the [tariff notes](TARIFFS.md).

## Checks

- Bills worked out by hand from the official text, nearly all before the code was written, with the working shown:
  [`tests/fixtures/bills`](../tests/fixtures/bills)
- On random homes: using more never lowers a bill, units are never created, and splitting the steps
  changes nothing

The hand-worked bills were not compared with bills from the suppliers.
