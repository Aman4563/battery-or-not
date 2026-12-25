# How the planner works

The planner decides, at every step, how much to charge or discharge the battery and the car. It plans
against the whole monthly bill of the [bill calculator](method.md), not against a price for each hour.

## Three steps

1. **Once a day, the rest of the billing month.** The forecast for the rest of the month and the full bill
   become one problem for the [HiGHS](https://highs.dev) solver. A yes/no variable stands for each slab
   that reprices every unit and each row of the fixed charge, so the solver compares every way for the
   month to end. In the last days of a month the next month is planned with it. The car can wait for that
   month, and what waits is not free.
2. **At every step, the next 36 hours.** This plan stays in the slab that the daily plan chose. It
   takes the use expected after the 36 hours, and what stored energy is worth then, from the plan so far.
3. **At every step, the real price.** The simulator runs the new plan, the plan so far and doing nothing to
   the end of the period, and the bill calculator prices each. The cheapest is carried out, for one step.

## Never dearer than doing nothing, if the forecast is right

Step 3 gives a property that doesn't depend on the solver or on the equations. **If the forecast comes
true, the period costs no more than doing nothing. If the forecast is wrong, it can cost more.** So can a
year of several periods, since each period is planned without knowing the later ones.

The period goes from now to the end of the month. In the last two and a half days it goes to the end of
the next month. What is left then counts like this:

| Left at the end | Counts as | Why |
|---|---|---|
| Energy in the battery | Nothing | The end is over a day away and moves on before it is reached. So a plan never looks cheaper because it ends with a full battery |
| Credit on the bill | Its full amount | The next bill takes it off |
| Banked solar units | The lowest price of a unit, or the year-end rate if units were also left over last month | Nobody knows yet what they will save |

The worth of a banked unit is a guess, so it only counts against a plan. A plan gets nothing for leaving
more units than another one, and it pays this worth for each unit that it uses up. A used-up unit may
still turn out to have been worth more later. That risk is at most the difference to the dearest price.
At the end of March the bill itself settles the units, so nothing is guessed.

## What is proven

There are two claims about a plan. Neither says anything about the real future. Each plan states where its
period ends and what a left-over unit counts for.

| Claim | Proven | Not proven |
|---|---|---|
| Month plan | For this forecast, no schedule costs over Rs 2 less than this one does by the bill calculator, up to the end that the plan states, with what is left counted as above. Every slab branch was solved to a proven optimum, the branches cover every case, and that solve kept no distance from any limit | Nothing about the real future |
| Next 36 hours | The best schedule for the import allowance and end value it was given, among those that stay as far from every limit as the plan says | Not that the allowance was right for the month |

A claim that can't be shown is not given. The month claim is dropped if

- the solver stops early,
- the forecast ends before the month does, or expects a power cut,
- the battery is below its reserve, or
- the real price of the plan is over Rs 2 above the proven least, or below it.

It ends with its month. The 36-hour claim is dropped if the month's slab can't be kept, and there is none in
a power cut or when the plan so far stays the cheapest.

## Choices that matter

- **A small distance from each limit.** One watt-hour over a limit can reprice the whole month. The solver
  first finds the least cost with no distance. Then the plan is made again in the same slabs, 0.05 units
  (or kW) away from each limit. If its real price is over Rs 1 above the least, other distances from 0 to
  0.5 are tried, always in the same order and ten in all at most. The hourly plan has three. Each plan says
  which one it used. A demand peak that is already over counts as it was.
- **A limit on work, not on time.** A solve stops after a set number of branches. A limit in seconds would
  make the plan depend on how busy the computer is.
- **Whole watt-hours.** The simulator rounds down what each step adds to the battery. So a planned charge is
  rounded up. The equations count the exact gain, so a battery that is to be filled can still end short of
  full, by less than one watt-hour for each step in which it charges.
- **No buying and selling in the same step.** A meter only sees the difference. Under some rules the
  equations would show a gain from doing both, so a yes/no variable stops them.
- **Power cuts.** Without the grid nothing can be exported. The home uses the sun first and the battery
  takes what it can of the rest. We assume that the solar plant is throttled to that, so what is left
  over is never made and no meter counts it. The simulator and the planner both do this. The planner's own
  forecast never expects a cut, so it doesn't prepare for one, other than by keeping the reserve.
- **If the solver finds no plan**, the best of the eight simple rules stands in, by its real price.
- **Wear** is a cost for each kWh that the battery gives.
- **Forecast.** For now, tomorrow is expected to be the same as the last 24 hours. The planner is given
  no knowledge of the future. A test changes the future and checks that earlier decisions stay the same.

## How it is tested

- The bill as equations is compared with the bill calculator on random homes, for every tariff and
  scheme.
- In small cases, every schedule on a grid is priced by the bill calculator, and none may be cheaper than
  the plan. The cases cross the end of a month, use slab limits, and carry units between months.
- **With a perfect forecast its real cost is compared with a lower bound**, for every tariff and every
  reading of its rules. The home has evenings on which the car needs nearly every hour at full power. The
  planner may cost at most Rs 2 a month more than the bound. The allowance covers rounding, in the bill
  and in the battery, and the distance from limits.
- The same is done for three harder homes, each with its own largest gap. A home that would end just under
  a limit misses the bound by at most Rs 1 a month. A car that stays across the end of a month misses by
  at most Rs 2 in two months, except up to Rs 95 under Bihar's same-zone reading. Units carried into the
  next month miss by at most Rs 2, except up to Rs 20 under Kerala's 2025 net metering and up to Rs 55
  under Bihar's same-zone reading. The large gaps have one cause: the bound sees both months at once,
  while the planner plans a day and 36 hours at a time and, under same-zone netting, can't match how an
  exported unit cancels an import across the boundary.
- 540 months end within 0.1 units or 0.1 kW of a limit, on both sides of every limit of every tariff. The
  planner may never cost more than doing nothing.
- With a perfect forecast it is no dearer than any simple rule in the cases tested: the last days of one
  month in steps of an hour, for each tariff and scheme, with one 5 kWh battery that loses 5% each way and
  the rules tuned on that same home. Some cases tie.

## The lower bound

`lower_bound` gives the least that a home could have paid, whatever controls its battery and its car.

> No controller, whatever it knows, can have a lower real bill plus wear for that home, tariff and period.

It solves all the months together, since units, credit and stored energy pass from one to the next. It
knows the whole future, and it may do slightly more than the simulator allows: lose stored energy, use
the part held back for cuts, and let the car miss energy at the simulator's price of Rs 25 for each kWh.
Rs 0.25 a month is taken off, since a bill rounds each line to a paisa. If the solver stops early, the
result is the limit that it had proven and not the best plan it had found.

The claim is about this simulator, in which the battery starts empty. It does not say that any controller
could reach the bound. The tests run rules, random controllers and a controller that forgets the car,
with and without power cuts, and none may score below it.
