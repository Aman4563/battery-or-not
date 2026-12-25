"""Command line entry point."""

from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import Annotated

import typer

from batteryornot import __version__, listing
from batteryornot.compare import Comparison, compare, example_home
from batteryornot.home import Battery, simulated_home, sun_year
from batteryornot.meters import Refused
from batteryornot.profile import profile
from batteryornot.screening import screen
from batteryornot.solar import read_power
from batteryornot.tariff import SCALE, load, tariff_ids
from batteryornot.weather import CITIES, PLACES, SUN_FROM, fetch

# A crash report must never show variables. They could be readings of a home that is kept apart.
app = typer.Typer(add_completion=False, pretty_exceptions_show_locals=False)
homes_app = typer.Typer(help="Real homes: the files they come from, and which ones can be used.")
app.add_typer(homes_app, name="homes")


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
        f"Sun and temperature: NASA POWER, {CITIES[name]}, the year from {SUN_FROM:%B %Y}, "
        "the same for every home."
    )
    show(compare(made_up, home, Battery(5000, 2500), tariff, round(wear * SCALE)))


def show(result: Comparison) -> None:
    if result.simulated:
        typer.echo(f"SIMULATED: {' and '.join(result.simulated)}. Not a result about real homes.")
    for caveat in result.caveats:
        typer.echo(f"- {caveat}")
    typer.echo(
        "Average rupees a year: bills, battery wear and missed car energy, without the battery's "
        "price."
    )
    for reading in result.readings:
        typer.echo(f"\n{reading.home.scheme}\n  {reading.choices}")
        for one in reading.rules:
            typer.echo(f"  {one.rule.name:34} {one.paise / 100:>10,.0f}  {one.rule.settings}")
            typer.echo(
                f"  {'':34} {'':>10}  the car missed {one.missed_car_wh / 1000:,.1f} kWh, and "
                f"{one.unserved_wh / 1000:,.1f} kWh of use had no power"
            )
        typer.echo(f"  chosen on the training homes: {reading.best}")
        typer.echo(f"  {'the battery saves':34} {reading.battery_saves / 100:>10,.0f}")
    if len(result.readings) > 1:
        same = "agree" if result.agree else "disagree. It depends on the reading"
        typer.echo(f"\nOn whether a battery lowers the yearly cost, the readings {same}.")


Folder = Annotated[Path, typer.Option("--folder", help="Where the files with the readings are.")]
HOMES = Path(".cache/homes/files")


@contextmanager
def _faults_in_one_line() -> Iterator[None]:
    try:
        yield
    except Refused as fault:
        typer.echo(f"{fault}", err=True)
        raise typer.Exit(1) from None


@homes_app.command("list")
def list_homes(folder: Folder = HOMES) -> None:
    """Make the list of homes again from the names of the meters, and compare it with ours."""
    with _faults_in_one_line():
        cities, left_out = listing.meters(listing.checked(folder))
    for city, count in sorted(Counter(cities.values()).items()):
        typer.echo(f"{city}: {count} meter{'' if count == 1 else 's'}")
    typer.echo(f"Rows that aren't whole and gave no name: {sum(left_out.values())}")
    if listing.listed(cities) != listing.homes():
        typer.echo("This is not the committed list.", err=True)
        raise typer.Exit(1)
    typer.echo("It is the same as the committed list.")


@homes_app.command("screen")
def screen_homes(folder: Folder = HOMES) -> None:
    """Say which homes can be used, by the rules as first written and as changed.

    It opens every reading, which takes minutes.
    """
    homes = listing.homes()
    with _faults_in_one_line():
        found = screen(listing.holding("readings", folder), homes)
    for home in homes:
        first, now = (
            "; ".join(sorted(why)) or "usable"
            for why in (found.verdicts[home.home].first, found.verdicts[home.home].now)
        )
        typer.echo(f"{home.home}  {home.city:8}  {home.group:10}  {first}  now: {now}")
    typer.echo("\nDays of the year that the source doesn't have:")
    for city, days in found.not_in_source.items():
        typer.echo(f"{city}: {', '.join(f'{day}' for day in sorted(days)) or 'none'}")
    typer.echo()
    for line in profile(homes, found):
        typer.echo(line)
