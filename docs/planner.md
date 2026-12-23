# How the planner works

The planner decides, at every step, how much to charge or discharge the battery and the car. It plans
against the whole monthly bill of the [bill calculator](method.md), not against a price for each hour.

## Two plans

1. **Once a day, the rest of the billing month.** The forecast for the rest of the month and the full bill
   become one problem for the [HiGHS](https://highs.dev) solver. A yes/no variable stands for each slab
   that reprices every unit and each row of the fixed charge, so the solver compares every way for the
   month to end.
2. **At every step, the next 36 hours.** This plan stays in the slab that the daily plan chose. It
   takes the use expected after the 36 hours, and what stored energy is worth then, from the daily plan.
   Only its first step is carried out.

## What is proven

There are two claims about a plan. Neither says anything about the real future.

| Claim | Proven | Not proven |
|---|---|---|
| Month plan | The daily solve covers the rest of the billing period. Every slab branch is solved to a proven optimum and the branches cover every case. So the cheapest one is the best plan for the forecast of the rest of the period | Nothing about the real future |
| Next 36 hours | The best schedule for the import allowance and end value it was given | Not that the allowance was right for the month |

A claim is dropped if the solver stops early, or if the forecast ends before the month does.

## Choices that matter

- **A small distance from each limit.** One watt-hour over a limit can reprice the whole month, so plans
  stay 0.02 units below limits that do this, and the daily plan 0.05 units. The claims are about the problem with that distance in it.
- **A limit on work, not on time.** A solve stops after a set number of branches. A limit in seconds would
  make the plan depend on how busy the computer is.
- **No buying and selling in the same step.** A meter only sees the difference. Under some rules the
  equations would show a gain from doing both, so a yes/no variable stops them.
- **What is left at the end of the month.** Stored energy is worth the lowest price a unit can have.
  Unused solar units are worth the same, or the year-end rate if units were also left over last month.
- **Wear** is a cost for each kWh that the battery gives.
- **Forecast.** For now, tomorrow is expected to be the same as the last 24 hours. The planner is given
  no knowledge of the future. A test changes the future and checks that earlier decisions stay the same.

## How it is tested

- The bill as equations is compared with the bill calculator on random homes, for every tariff and
  scheme.
- In small cases, every schedule on a grid is priced by the bill calculator, and none may be cheaper than
  the plan. The cases cross the end of a month, use slab limits, and carry units between months.
- With a perfect forecast, the planner costs less than every simple rule over the last days of a month,
  even when the rules are tuned on that same home.
