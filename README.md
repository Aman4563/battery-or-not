# battery-or-not

Find out whether a home battery pays on your electricity tariff, and what it should do each day.

> **Status:** in development. Nothing has been measured yet, so there are no results here.

## What is here today

The electricity tariffs for homes in Kerala, Bihar and Maharashtra, with the page each rate was read on.
Some rates are missing and Kerala's solar rules are in dispute: see [the tariff notes](docs/TARIFFS.md).

```sh
uv sync
uv run batteryornot tariffs
```

There is also a bill calculator, used from Python: see [how a bill is worked out](docs/method.md).
A [simulator](docs/simulator.md) runs simple battery rules through a year, and a
[planner](docs/planner.md) plans the battery against the whole monthly bill. The homes are made up,
so its figures only show that it works. They don't say whether a battery pays.
By the [rules for real homes](docs/real-homes.md) as first written, no real home can be used. After one change to
them, 11 of 84 can: see [what the data holds](docs/data-profile.md). No tariff or battery has touched a real
home yet.

The bill calculator, the simulator and the simple rules are also written in TypeScript, for a page to run
in the browser. There is no page yet. Code that turns yearly costs into
[one sentence](docs/answer.md), yes, no or "it depends", is there too. It weighs that against
[what sellers ask](src/batteryornot/what_sellers_ask.json) for a battery. It counts money only: light during
a power cut is not counted. No sentence about a real tariff has been produced yet.

This is not financial advice.

## Licence

[Apache-2.0](LICENSE). See also the [data terms](docs/DATA_TERMS.md).
