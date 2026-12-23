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

It can't work out a bill or give advice yet.

This is not financial advice.

## Licence

[Apache-2.0](LICENSE). See also the [data terms](docs/DATA_TERMS.md).
