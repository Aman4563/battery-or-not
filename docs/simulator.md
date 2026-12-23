# How a home is simulated

`simulate()` in [`sim.py`](../src/batteryornot/sim.py) runs one home through a year, one step at a
time. The year is then billed by the [bill calculator](method.md).

**Household use and car trips are made up for now.** Real homes come later. Until then every output
says "SIMULATED", and the figures only show that the tool works.

## What a controller may know

At each step a controller sees the present step, everything that is over, the battery's charge, and when
a plugged-in car leaves. It never sees a later step. A test changes the future of a home and checks that
no earlier decision changes, and another test checks that a controller that does look ahead is caught.

A controller asks, and the simulator decides what is possible. Requests beyond the limits of the
battery or the car are cut down and counted.

- The car is always charged in time if there is enough time, even if the controller forgets it.
- The battery starts empty. Energy left at the end of the year earns nothing.
- In a power cut the home runs on its battery, including the part held back for cuts. Without a battery
  the solar plant shuts down as well.
- Each step is netted as a whole. With one-hour steps, some use within the hour is hidden.

## Solar

Output comes from hourly sunlight, temperature and wind for April 2020 to March 2021, from NASA POWER.
Panels are tilted at the latitude and face south. Fixed losses are 14%.

The model was compared with the long-term average in the Global Solar Atlas, in units a year from 1 kW:

| Place | Model | Atlas | Gap |
|---|---|---|---|
| Kochi | 1,531 | 1,570 | -2.5% |
| Patna | 1,341 | 1,438 | -6.7% |
| Pune | 1,492 | 1,593 | -6.3% |

One year is compared with a long-term average here, so a gap is expected. Run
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

The hours are chosen on half of the homes, and the costs are measured on the other half.

## Comparing them

```
uv run batteryornot weather
uv run batteryornot compare bihar-ds2
```

The comparison is worked out for every way in which the solar rules can be read. If the readings
disagree on whether a battery lowers the yearly cost, it says that it depends. The price of the battery
is not included, only wear for each unit it gives.
