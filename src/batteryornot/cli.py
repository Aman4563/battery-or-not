"""Command line entry point."""

from datetime import date
from pathlib import Path
from typing import Annotated

import typer

from batteryornot import __version__
from batteryornot.compare import Comparison, compare, example_home
from batteryornot.home import Battery, simulated_home, sun_year
from batteryornot.solar import read_power
from batteryornot.tariff import SCALE, load, tariff_ids
from batteryornot.weather import CITIES, PLACES, SUN_FROM, fetch

app = typer.Typer(add_completion=False)


def _print_version(value: bool) -> None:
    if value:
        typer.echo(__version__)
        raise typer.Exit


@app.callback(invoke_without_command=True)
def main(
    ctx: typer.Context,
    version: Annotated[
        bool,
        typer.Option("--version", callback=_print_version, is_eager=True, help="Show the version."),
    ] = False,
) -> None:
    """Find out whether a home battery pays on your electricity tariff."""
    if ctx.invoked_subcommand is None:
        typer.echo(ctx.get_help())


@app.command()
def tariffs() -> None:
    """List the tariffs, their dates, any legal dispute, and what each one leaves out."""
    for tariff_id in tariff_ids():
        tariff = load(tariff_id)
        state = tariff.status.state.replace("_", " ")
        typer.echo(f"{tariff.id}  {tariff.valid_from} to {tariff.valid_to}  {state}")
        typer.echo(f"  {tariff.covers}")
        for scheme in tariff.solar:
            typer.echo(f"  solar: {scheme.name} ({scheme.status.state.replace('_', ' ')})")
        for gap in tariff.missing:
            mark = ", could change the answer" if gap.could_change_answer else ""
            typer.echo(f"  not included{mark}: {gap.item}")
        typer.echo()


CACHE = Path(".cache/solar")


@app.command()
def weather() -> None:
    """Download hourly weather from NASA POWER into .cache/solar."""
    CACHE.mkdir(parents=True, exist_ok=True)
    for name, place in PLACES.items():
        path = CACHE / f"{name}.json"
        if path.exists():
            typer.echo(f"{path} is already here")
            continue
        text = fetch(place)
        read_power(text)
        path.write_bytes(text)
        typer.echo(f"{path} downloaded")


@app.command("compare")
def compare_rules(
    tariff_id: str,
    homes: Annotated[int, typer.Option(min=2, help="How many made-up homes.")] = 4,
    wear: Annotated[float, typer.Option(min=0, help="Battery wear in rupees per kWh.")] = 4,
    scheme: Annotated[str | None, typer.Option(help="A solar scheme of the tariff.")] = None,
) -> None:
    """Compare simple rules on MADE-UP homes. This checks the tool. It is not advice.

    It tries hundreds of settings on whole years, so it can take many minutes.
    """
    if tariff_id not in tariff_ids():
        raise typer.BadParameter(f"choose one of: {', '.join(tariff_ids())}")
    tariff = load(tariff_id)
    schemes = [s.id for s in tariff.solar]
    if scheme and scheme not in schemes:
        raise typer.BadParameter(f"choose one of: {', '.join(schemes)}")
    name = next(name for name in PLACES if tariff_id.startswith(name))
    path = CACHE / f"{name}.json"
    if not path.exists():
        typer.echo("run 'batteryornot weather' first", err=True)
        raise typer.Exit(1)
    place, hours = read_power(path.read_bytes())
    sun, air = sun_year(place, hours, SUN_FROM)
    made_up = [simulated_home(f"{i}", date(2026, 4, 1), sun, air) for i in range(homes)]
    home = example_home(tariff, scheme)
    typer.echo(
        f"Sun and temperature: {CITIES[name]}, the year from {SUN_FROM:%B %Y}, the same for every "
        "home."
    )
    show(compare(made_up, home, Battery(5000, 2500), tariff, round(wear * SCALE)))


def show(result: Comparison) -> None:
    if result.simulated:
        typer.echo(f"SIMULATED: {' and '.join(result.simulated)}. Not a result about real homes.")
    for caveat in result.caveats:
        typer.echo(f"- {caveat}")
    typer.echo("Average rupees a year: bills plus battery wear, without the battery's price.")
    for reading in result.readings:
        typer.echo(f"\n{reading.home.scheme}\n  {reading.choices}")
        for one in reading.rules:
            paise = "refused" if one.paise is None else f"{one.paise / 100:,.0f}"
            typer.echo(f"  {one.rule.name:34} {paise:>10}  {one.rule.settings}")
            if one.missed_car_wh or one.unserved_wh or one.paise is None:
                typer.echo(
                    f"  {'':34} {'':>10}  the car missed {one.missed_car_wh / 1000:,.1f} kWh, and "
                    f"{one.unserved_wh / 1000:,.1f} kWh of use had no power"
                )
        saves = reading.battery_saves
        typer.echo(f"  chosen on the training homes: {reading.best}")
        amount = "no answer" if saves is None else f"{saves / 100:,.0f}"
        typer.echo(f"  {'the battery saves':34} {amount:>10}")
    if len(result.readings) > 1:
        same = "agree" if result.agree else "disagree. It depends on the reading"
        typer.echo(f"\nOn whether a battery lowers the yearly cost, the readings {same}.")
