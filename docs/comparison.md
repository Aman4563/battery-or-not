# The planner against the simple rules: setup

This page says how the planner is compared with the simple rules. [Rules in force](#rules-in-force) is what
holds now. Below it is the history: the first setup and every later change, with what was known when each was
written.

## Rules in force

As of 26 December 2026, after the [eighth correction](#eighth-correction-26-december-2026).

**What has been run.** Version 1 of the forecast, on two made-up homes. That was a rehearsal. It decides
nothing, and its figures are not published. There are also 14 records for Kerala, made on the same homes
with a forecast that was built by mistake. Their costs stay unopened. They are used for nothing and won't
be reported. No more runs are made on made-up homes, and the script refuses other forecasts on them.

**Forecasts.** Version 1, `SameAsYesterday`, repeats the last day. Version 2, `SimilarDays`, averages the
last 7 complete days. Neither is tuned. A version that plans for several possible days at once isn't built.

**Homes.** Real ones only, under [the rules for real homes](real-homes.md): one year, April 2020 to March
2021, which is a Covid year. [Eleven homes](data-profile.md) can be used. The simple rules are tuned on the 7
tuning homes. The other four, 1 validation home and 3 test homes, are opened together, once, at the end.

**What is compared.** Each home has a car, and battery wear costs ₹4 a kWh. The gain is the cost of the
best tuned rule less that of the planner. The cost is the yearly bill, the wear, and the energy that a car
missed at ₹25 a kWh. There are four arms: Kerala with net metering, Kerala with net billing, Bihar and
Maharashtra. Each is run under every reading of its solar rules. These arms and readings are fixed. All of it
is repeated with every home's use moved one hour earlier and one hour later. That is only described.

**What is said about it.** All eleven homes are case studies. Each is shown by itself, without intervals, and
nothing is said about homes in general.

**The learned policy isn't part of this release.** Seven homes to train on and one to decide by are too few to
judge it. How it was to be decided is in the [seventh correction](#seventh-correction-26-december-2026).

**Still open.** For real homes: which dated tariff file of each arm is applied to their year, the size of
the battery, the size of the solar plant, the connected load, the car stays and the weather. All of it, the
tariff files and the battery included, is fixed here before the first run.

## The first setup

**This section, up to "Changes disclosed before the run", was written and committed before any whole-year
result existed.** Only its struck-out words and one mention of the planner's change were edited since. It
fixed the question, the homes, the tariffs, the opponent and the statistic, so that the result could not
be chosen after the numbers were seen. The script (`scripts/run_comparison.py`) and the seeds were
committed with it, so anyone can make version 1's figures again.

The homes are **simulated**. The figures the run produces are for building and checking the
planner only; they are **not** a claim about any real home, and they are kept out of this
repository. What is public is the recipe, not the output.

### The question

On a forecast that only repeats yesterday, does the planner cost **less than the best simple rule**
over a whole settlement year? The planner is already proven never to be dearer than doing nothing
under its own forecast (see `planner.md`); this asks whether its hour-by-hour solving beats the
kind of fixed rule a battery can follow on its own.

### What is fixed

| Item | Value |
|---|---|
| Code | `main` at commit `87303de`; the planner's solve limit `NODES = 2000` and window of 36 hours |
| Period | One settlement year, 1 April 2026 to 31 March 2027, in one-hour steps. The battery opens empty; units or energy left at the end count for nothing |
| Homes | `simulated_home("0")` … `simulated_home("3")`, each seeded only by its name. Split by the SHA-256 of the name (`compare.split`): **tuning = {0, 3}**, **~~measured~~ made-up evaluation homes = {1, 2}** |
| Home shape | `example_home`: 5 kW connected load, three phase, 3 kW of solar, billed by time of day where the tariff allows it |
| Weather | Each tariff's own hourly series, from `batteryornot weather`, for the place in its data. Pinned by SHA-256 below |
| Battery | 5 kWh usable, 2.5 kW, keeping 95% in each direction |
| Wear | Rs 4 a kWh is the main case and is run **first**; Rs 1 a kWh is the second and is reported whatever it says |
| Tariffs / arms | Kerala (net metering), Kerala (net billing), Bihar, Maharashtra — the four arms in `run_comparison.ARMS`. Each arm is run under **every reading** its solar rules allow (`bill.ways`); the reading index is that function's order |
| Opponent | The cheapest of the eight rules in `rules.RULES`, batteries or not, each tuned and the winner picked **only on the two tuning homes** |
| Planner | `SameAsYesterday` forecast, billed with the reading's own choices. None of its settings is tuned on any home |
| Cost | Bills, plus battery wear, plus any energy a car missed priced at the simulator's fixed Rs 25 a kWh, on each ~~measured~~ made-up evaluation home |

#### Weather series (SHA-256)

    kerala.json       1b1c8bdacc0fc336a4f172501875fc7bb84e77d052f9584b965dfe6cd9b4cee7
    bihar.json        e70bcf93c54e8bbd9f823270eb0bc763295117018bfffef06a7128461c23e24d
    maharashtra.json  5e6014195372e11a5cb7645fa7baa4796b4986e72788c59aa3818f23cf42ad26

### The rule set

The eight rules of `rules.RULES`, each with its settings chosen on the tuning homes. At least two
carry **no battery** (`do nothing`, `charge the car later`), so there is always a battery-free
opponent; `compare` refuses to run without one. The rules are: do nothing; charge the car later;
store spare sun; save the battery for the evening; export in the evening; fill from the grid when
cheap; fill when cheap and export at peak; watch the month's units. The car time, the battery's
serving hours and the other settings are each searched on the tuning homes alone.

### The statistic and what counts as a win

For each arm, each reading and each wear, the figure reported is the **paired difference**, planner cost
minus best-rule cost, on **each** of the two ~~measured~~ made-up evaluation homes, with the min–max
spread across the two. The planner wins a reading if its average over the two ~~measured~~ made-up
evaluation homes is below the best rule's. The number of ~~measured~~ made-up evaluation homes it wins in
(0, 1 or 2) is reported beside it. An arm's answer holds only if it is the same under every reading of
that arm; otherwise it depends on the reading. **If a simple rule wins, that is reported as it is.**

### Limits of this comparison, stated up front

- **Two ~~measured~~ made-up evaluation homes.** This can show the planner is sound or broken, which is
  the registered question. It **cannot** show how often the planner wins across households, so **no
  statistical interval is given** and none should be read in.
- **One weather series per tariff.** All homes of a tariff share one sun and temperature series, so even
  many more homes would vary household load only, not weather.
- The figures are simulated and stay local; they say nothing about real homes.

### The split-equals-whole check

The planner is deterministic (its solves are limited by branches, not by the clock), so a run
carried out in parts across several lock sessions must give exactly the figures of a single run.
`run_comparison.py --check-split` runs one arm's planner jobs all at once and then one at a time
and requires every field to match.

### Changes disclosed before the run

All of these were made **before any whole-year number existed**, and the setup above is unchanged
by them.

- **Early look (2026-12-23).** One early try — a single month of April, two ~~measured~~ made-up
  evaluation homes, an older rule set, Bihar only — had the simple rules ahead of the planner in every
  block. It gave banked units no value at the month's end and was stopped. Whole years were already
  ordered, so this setup is not chosen to change that outcome. No rupee figure from it is carried here.
- **Missed car energy priced (2026-12-23).** A car's missed energy is charged at Rs 25 a kWh, the same
  for the rules and the planner. These homes have no power cuts, so the car is always charged in time and
  this should move nothing.
- **Margin and limits fix (2026-12-23).** With a perfect forecast the planner was paying more than it had
  to in made-up Bihar homes: it keeps a small distance from the rates where the bill jumps, but it
  wrongly applied that distance to a demand peak already passed, and gave up a limit when rounding had
  used the distance. Both were fixed. Its solves were also changed to be limited by branches, not
  seconds, so results no longer depend on machine load. Found by comparing the planner with the lower
  bound, not with the rules.
- **Review fixes (2026-12-24).** An independent review found more of the same kind, some making the
  planner's own claim wrong: a month ending just under a limit was counted as over it; car energy charged
  after a month end was free to the planner; a claim could be given when false. All were fixed, and the
  planner was changed so that at every step the exact bill prices the new plan, the plan so far and doing
  nothing to the end of the period, and the cheapest is carried out. Energy left in the battery now
  counts for nothing, and a leftover solar unit counts only against a plan.

## Forecast versions and the first gate

Added after version 1's results were seen, and before any cost made with another forecast was opened.
The first setup and version 1's result are unchanged. The planner can be given three versions of a
forecast:

1. **v1, yesterday repeated** (`planner.SameAsYesterday`). This is the naive forecast of
   the first setup, and its result stands as reported.
2. **v2, the average of the past days** (`forecast.AverageOfPastDays`). Each later day is expected
   to be the average, slot by slot, of the days seen so far, with the car stay repeated at the
   average need. It is a single trajectory the existing deterministic planner consumes, so the
   planner is **not** changed.
3. **v3, about ten possible days solved together with one shared first step.** This is a proposal.
   It is a stochastic, multi-scenario solve, which the deterministic planner does
   not support; building it would change the solver. It is **left open and not run
   here.**

**The deciding case.** The first gate, which decides whether the learned policy is tried, turns on **wear
Rs 4, a home with a car**. The simulated homes already have cars, so the deciding case is wear Rs 4 over
all of each arm's readings, on the two ~~measured~~ made-up evaluation homes — 24 planner home-years per
forecast version. Only the better forecasts need running; v1 had already been run at wear Rs 4. The gate
is read from v1 against v2: whether a better forecast closes the gap to the best tuned rule. If v2 barely
moves the gap, the planner does not beat the simple rules even with a better forecast; if it largely
closes it, forecast quality is the lever. The same limits hold: two ~~measured~~ made-up evaluation homes
(no interval) and one weather series per tariff.

## Correction, 24 December 2026

Written after version 1's results were seen, and before any cost made with another forecast was
opened. Where it differs from the section above, it replaces that.

**A mistake.** The second version was meant to average past days that are similar. What was built
first, `AverageOfPastDays`, averages every day since the start. The section above wrongly gives it
as the version that was meant. 14 records, all for Kerala, had been made with it when this was found. Only
their names, count, format and timings had been looked at, not their costs. They stay as a partial
extra: no more are made, ~~they are reported whatever they say~~ (replaced in the fifth correction), and the
gate never uses them.

**Version 2 is now `SimilarDays`.** It averages the last 7 complete days, slot by slot. That "similar"
means this is our choice. Seven days hold each weekday once and
stay in season. The 7 is not tuned, and there is no second try after the results.

- A day is complete when it is over and every slot was seen. Any other day is left out.
- With fewer than 7 complete days, those there are count. On the first day there are none, so the
  present load goes on, with no sun and no car.
- One car stay is expected each day if any began in those days, at their average arrival, length
  and need. The home may charge on fewer days than that. A stay belongs to the day it began, also
  if it crosses midnight. Its need is held to what the charger can give in its length.
- With no stay in those days, no car is expected.
- Today is in no average. It only tells whether today's car has come, so that it isn't expected
  twice. Nothing later than the present step is used.

**The gate.** The section above left out the threshold. It had been set before any comparison was run: with
a car and wear at ₹4, the learned policy is skipped if the planner's gain over the best tuned rule, on
validation homes, is less than ₹500 a year and less than 3% of the bill in every Indian tariff.

How to apply it here had not been settled. These choices were written before any percentage was worked
out, but with version 1's rupee differences known, including where readings disagree:

- **Homes.** ~~The two measured homes stand in for validation homes.~~ Withdrawn, see the second
  correction. They are made up.
- **Gain.** The best tuned rule's cost less the planner's, averaged over the two homes. Each home is
  shown as well.
- **3% of the bill.** The main figure of this project is the yearly bill plus wear, so the gain is divided
  by the best tuned rule's average cost on the same two homes: bill, wear and missed car energy.
  Wear makes this a little larger than the bill alone, and so the percentage a little smaller.
- **Tariff.** Each of the four arms counts as one, so any of them can reach the threshold.
- **Readings.** ~~An arm reaches the threshold if the gain is at least ₹500 or at least 3% under every
  reading. If only some readings reach it, that does not count as reached.~~ Replaced in the second
  correction.
- **Forecasts.** Versions 1 and 2 are each held to this. The policy is skipped if no arm reaches the
  threshold with either.

**A diagnostic: the perfect forecast.** After version 2, the same 24 home-years are run with `Known`,
which sees the whole future. No real home can have it, and it is not an input to the gate. It tests
two explanations that are **untested** until then: that the forecast is what holds the planner back,
and that a wrong forecast is why it ever costs more than doing nothing. Where the planner is dearer
even with a perfect forecast, the forecast alone doesn't explain it.

## Second correction, 24 December 2026

Written with version 1's rupee results known, and with every cost of version 2 still unopened. Where it
differs from anything above it in this history, this one holds.

**The gate is not decided here.** It is meant for validation homes, which are real. All the
homes in this comparison are made up, so no result here can decide it, whichever forecast is used.
The gate waits for real validation homes. The comparison with version 1 is a rehearsal on two made-up
homes: it shows that the parts work together, and nothing about real homes.

**Names.** Homes 1 and 2 were called "measured homes", which reads as if they had been metered. They
are now "made-up evaluation homes". The old word is struck through where it stood.

**No more runs on made-up homes.** `SimilarDays` is kept for the real homes, but its 24 home-years and
the 24 with the perfect forecast are cancelled. Neither had started. The 14 records of the mistaken
forecast stay unopened. The two explanations that the perfect forecast was to test remain untested.

**How readings count.** The learned policy is to be skipped only if the gain is under the threshold in
every tariff. So, with the threshold and the other choices as above:

- If no arm reaches the threshold under any reading, the policy is skipped.
- If an arm reaches it under every reading, the policy opens.
- If arms reach it only under some of their readings, the gate says "depends on the reading". The policy
  is not skipped, but only its 15-minute trial opens.

This replaces the first correction's rule, which leaned towards skipping. Averages over homes will be
over all the validation homes.

## Third correction, 24 December 2026

Also written with version 1's rupee results known and every cost of version 2 unopened.

**The year for real homes.** It is April 2020 to March 2021 for every home, the only whole settlement
year in the data. It is a Covid year, and that is said beside every result. The plan had been to test on
the last 12 months. That is replaced by a test on homes that were kept apart. That shows how things go in
new homes, and not in a new year. [The rules for real homes](real-homes.md) were fixed before any file
was opened.

**No second source.** The fallback, 19 apartments, covers about nine and a half months, from
August 2013 to May 2014. That is no whole settlement year, and missing months are not made up, so it is
dropped. If the main data can't be had, the first gate stays undecided and the learned policy stays
closed. The first release is then a calculator and a simulation that is clearly labelled as made up. It
claims nothing about real homes.

## Fourth correction, 24 December 2026

After an independent review, with version 1's rupee results known, every cost of version 2 unopened and no
file on real homes opened.

**Wording.** Parts of this page and of the rules for real homes leaned on a private planning document.
They now say the same in their own words. That cleaning up changed no rule, and the git history has the
earlier text. The rules that did change are the ones below.

**Two edits to the history.** The section on forecast versions had said that it was added "before any
forecast-version number existed". That was wrong, since version 1's results were known, and it now says so.
The second and third corrections were given a note that version 1's rupee results were known when they were
written.

**Two forecasts together.** The first correction had already said that the learned policy is skipped only if
no arm reaches the threshold with either forecast. What was missing is when it is tried in full: an arm must
reach the threshold under every reading with one and the same forecast. Anything in between "depends on the
reading".

**Version 2's car.** The code didn't follow the rule that today's car isn't expected twice: a car that
came early was expected again in the evening. Now no other stay is expected on a day when one has begun.
The code also had a limit of 12 hours between stays that was never written down, and it is gone. An
average arrival between two steps used to move back and forth from hour to hour. Arrival and length are
now rounded once, to the nearest step and up from the middle. A stay is at most a day long, and none is
expected to begin before a plugged-in car leaves. Version 2 had not been run through a year.

**Real homes.** [Their rules](real-homes.md) changed too: the groups are made before any home is
screened, an hour is filled from at most 14 days away, and the counts beside each home are defined by the
minute.

## Fifth correction, 24 December 2026

**The 14 records.** The first correction promised to report the 14 Kerala records made with the mistaken
forecast, whatever they say. **This replaces that promise.** They stay unopened, are used for nothing and
won't be reported, because they come from made-up homes and from a forecast that was built by mistake.
This was decided with their costs still unopened, so what they say played no part in it.

**What is open for real homes.** The rules in force called the tariffs open and the arms fixed. The four
arms and their readings are fixed. What is open is which dated tariff file is applied to the real homes'
year. The size of the battery is open too. Both are fixed before the first run.

**A smaller set of homes** is taken in hash order within each group and city, and not only within each
city, so that no group can disappear.

## Sixth correction, 26 December 2026

Written after the readings of the tuning homes were seen, and before any cost, tariff or planner had touched a
real home.

**The year isn't whole.** The third correction called April 2020 to March 2021 the only whole settlement year
in the data. There is no other, but six days of it are missing, and in Mathura it ends on 20 February 2021.
[The rules for real homes](real-homes.md#changes) changed once because of this.

**The time of day.** The stamps of the real homes can be wrong by an hour and more. So the comparison is
repeated with every home's use moved one hour earlier and one hour later. That is only described, and decides
nothing.

## Seventh correction, 26 December 2026

Written after it was known which homes can be used, and before any cost, tariff or planner had touched a real
home.

**The learned policy isn't part of this release.** Seven homes to train on and one to decide by are too few to
judge it. So it is neither tried nor turned down, and no home is opened for it. Until now the rules in force
said this. The gain is averaged over all the validation homes. The threshold is a gain of at least ₹500 a year,
or at least 3% of the best tuned rule's cost. The decision about the learned policy:

| What the validation homes show | Then |
|---|---|
| Some arm reaches the threshold under every reading, all with the same forecast | It is tried in full |
| No arm reaches it under any reading, with either forecast | It is skipped |
| Anything else | "Depends on the reading": only a 15-minute trial |

**The homes that are kept apart.** The validation home was to be opened first, for that decision, and the test
homes at the end. Now all four are opened together, once, at the end.

**Case studies.** With fewer than 30 homes, each is reported as a case study. So the gain is no longer averaged
over homes, but shown for each one by itself. Nothing is said about homes in general. How many homes are run
was still open: it is all eleven.

## Eighth correction, 26 December 2026

Written after it was known which homes can be used, and before any cost, tariff, rule or planner had touched a
real home.

**A battery that is told to fill.** It stayed short of full, because of the same slip in three places. What a
charge adds to the battery is rounded down, and nothing made up for that. The simple rules asked for the
energy that was missing, and left out what is lost on the way in. The simulator let in a little less than
still fits. The planner rounded each planned charge to the nearest watt-hour. So under a rule the battery
stayed one watt-hour short and bought another in every step, which was lost. The planner asked for up to half
a watt-hour too little in a charge. Now all three round up. With the rules the battery gets full. A plan can
still end short of full, by less than one watt-hour for each step in which the battery charges, since it
counts the exact gain of each. The rehearsal on made-up homes was run with the old rounding, and it isn't
repeated.

## Results

Version 1's are kept local, outside this repository, since the homes are simulated. The 14 records of the
mistaken forecast are kept there too, unopened, and won't be reported. There are no others.
