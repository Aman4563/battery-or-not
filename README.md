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

There is also a bill calculator, used from Python so far: see [how a bill is worked out](docs/method.md).
A [simulator](docs/simulator.md) runs simple battery rules through a year. The homes are made up for now,
so its figures only show that it works. It can't say yet whether a battery pays.

This is not financial advice.

## Licence

[Apache-2.0](LICENSE). See also the [data terms](docs/DATA_TERMS.md).
