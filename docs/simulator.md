# How a home is simulated

`simulate()` in [`sim.py`](../src/batteryornot/sim.py) runs one home through a year, one step at a
time. The year is then billed by the [bill calculator](method.md).

**Household use and car trips are made up.** Every output says "SIMULATED", and the figures only show
that the tool works.

## What a controller may know

At each step a controller sees the present step, the steps that are over, the month's meter reading,
the battery's charge, and when a plugged-in car leaves. It never sees a later step. Tests change the
future of a home at every hour of the week, through two months, and check that no earlier decision
changes. Fourteen controllers that do look ahead, each in its own way, are caught. One kind can't be
caught by such a test: a controller that keeps a plan in a module, under something that all homes share.

A controller asks, and the simulator decides what is possible. Every request that is changed is counted.
What a controller sees is separate from what is billed, so ordinary code can't alter the bill.

- The simulator charges the car in time even if the controller forgets it, as long as the power stays on.
  If a cut falls late in its stay, the car can leave short. That energy is counted and always shown. **It
  costs Rs 25 for each kWh, which is our assumption.** The price is the same for every rule.
- In a power cut the home runs on its battery, including the part held back for cuts. Without a battery
  the solar plant shuts down as well.

## What is simplified

| Simplification | Makes a battery look |
|---|---|
| The battery does not lose capacity with age | Better |
| It draws nothing while it stands by | Better |
| Use and sun in the present hour are known exactly | Better |
| In a cut it carries the whole home, and solar runs even with an empty battery | Better for comfort. Worse in rupees: use without power costs nothing here, and the battery pays for its wear |
| It loses 5% on the way in and 5% on the way out, at any power and in any heat | Better |
| The time the car leaves is known exactly once it is plugged in | Better, for rules and planners that shift the car |
| Household use and car trips follow a made-up pattern | Unclear |
| Each hour is netted as a whole, so use and sun within the hour cancel | Unclear. Bills count less traffic both ways |
| Peak demand is an average over the hour. This matters in Bihar | Unclear. Short peaks are missed, with a battery and without |
| Solar output is 2.5% to 6.7% below the long-term average | Unclear. There is less spare sun to store |
| Wear is charged on the energy it gives, at one rate | Unclear. Real wear also depends on heat, age and depth |
| The battery starts empty, and what is left at the end earns nothing | Worse, by one charge at most |

## Solar

Output comes from hourly sunlight, temperature and wind for April 2020 to March 2021, from NASA POWER.
Panels are tilted at the latitude and face the equator. Fixed losses are 14%.

The model was compared with the long-term averages in the Global Solar Atlas. Output is in units a year
from 1 kW:

| Place | Model | Atlas | Gap | Sunlight on level ground, NASA against Atlas | Tilt, ours and the Atlas's |
|---|---|---|---|---|---|
| Kochi | 1,531 | 1,570 | -2.5% | -1.4% | 10 and 14 degrees |
| Patna | 1,341 | 1,438 | -6.7% | -5.1% | 26 and 23 degrees |
| Pune | 1,492 | 1,593 | -6.3% | -5.8% | 19 and 22 degrees |

Most of the gap is already in the sunlight. One year is also compared with a long-term average here. Run
`uv run python scripts/check_solar.py` to repeat it.

## Simple rules

| Rule | What it does |
|---|---|
| Do nothing | No battery. The car charges when it is plugged in |
| Charge the car later | No battery. The car waits for a set hour |
| Store spare sun | The battery fills from spare solar and serves the home at any hour |
| Save the battery for the evening | As above, but it serves only in evening hours |
| Export in the evening | It also sends stored energy to the grid in those hours |
| Fill from the grid when cheap | It also fills from the grid in set hours |
| Fill when cheap, export at peak | Both of the above |
| Watch the month's units | As above, but it fills from the grid only while the month is on course to end above a number of units, and exports stored energy only while it is not |

Every rule except the first can also wait with the car, charge it evenly, and hold the draw from the grid
under a limit. A rule with a battery can keep it from feeding the car, or fill it only partly from the
grid. Until 26 December 2026 a battery told to fill completely stayed one watt-hour short, and bought
another in every step.

The settings of each rule are chosen on half of the homes. The car's time and the battery's hours are
tried in every mix, and the rest one at a time until nothing gets cheaper. The cost is measured on the
other half. **All homes share one series of sun and temperature**, so the other half tests a rule on other
habits, not on other weather.

## Comparing them

```
uv run batteryornot weather
uv run batteryornot compare bihar-ds2
```

The comparison is worked out for every way in which the solar rules can be read. If the readings
disagree on whether a battery lowers the yearly cost, it says that it depends.

The rule to use is also chosen on the first half of the homes, out of all rules. A battery may always
stay idle, so a rule without one can be the choice. The price of the battery is not included, only wear
for each unit it gives.

`--scheme` picks another solar scheme, such as net billing in Kerala. The answer can differ there. The
output also lists what is missing from the bills and could change the answer.
