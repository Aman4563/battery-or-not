"""Command line entry point."""

from typing import Annotated

import typer

from batteryornot import __version__
from batteryornot.tariff import load, tariff_ids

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
