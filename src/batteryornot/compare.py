"""Compare simple rules on one tariff, under every way its solar rules can be read.

Each rule's settings, and the rule to use, are chosen on training homes. The cost is then measured
on other homes.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from functools import cache
from hashlib import sha256

from batteryornot.bill import Choices, Home, ways, year
from batteryornot.home import NO_BATTERY, Battery, HomeYear
from batteryornot.meter import Readings
from batteryornot.rules import RULES, Rule, tune
from batteryornot.sim import MISSED_CAR_RATE, missed_car_cost, simulate, wear_cost
from batteryornot.tariff import SCALE, FixedByDemand, Tariff


def split(homes: Sequence[HomeYear]) -> tuple[list[HomeYear], list[HomeYear]]:
    """Half for choosing the settings and half for measuring. The name alone decides the side."""
    if len({home.id for home in homes}) != len(homes) or len(homes) < 2:
        raise ValueError("at least two homes are needed, each with its own name")
    ordered = sorted(homes, key=lambda home: sha256(home.id.encode()).hexdigest())
    half = len(ordered) // 2
    return ordered[:half], ordered[half:]


@dataclass(frozen=True)
class Measured:
    """One rule on the homes it was not tuned on. Averages for a home, over the whole time."""

    rule: Rule
    paise: int
    """Bills, wear, and the car's missed energy at our own price for it."""
    missed_car_wh: int
    unserved_wh: int
    """Use that power cuts left without power."""


@dataclass(frozen=True)
class Reading:
    """The result under one way to read the rules."""

    home: Home
    choices: Choices
    rules: tuple[Measured, ...]
    without: str
    """The rule without a battery that was cheapest on the training homes."""
    best: str
    """The cheapest of all rules on the training homes. A battery may always stay idle, so this can
    be a rule without one.
    """

    def __getitem__(self, name: str) -> Measured:
        return next(m for m in self.rules if m.rule.name == name)

    @property
    def battery_saves(self) -> int:
        """The cost without a battery less the cost of the best rule, in paise. The battery's price
        is not in it.
        """
        return self[self.without].paise - self[self.best].paise


@dataclass(frozen=True)
class Comparison:
    readings: tuple[Reading, ...]
    simulated: tuple[str, ...]
    """What was made up. If this isn't empty, the figures say nothing about real homes."""
    caveats: tuple[str, ...] = ()

    @property
    def agree(self) -> bool:
        """Whether a battery lowers the yearly cost under every reading, or under none."""
        return len({reading.battery_saves > 0 for reading in self.readings}) == 1


@dataclass(frozen=True)
class Kept:
    """The part of a run that is needed again. A whole run of a year takes megabytes."""

    months: tuple[Readings, ...]
    discharged_wh: int
    missed_car_wh: int
    unserved_wh: int


def compare(
    homes: Sequence[HomeYear],
    home: Home,
    battery: Battery,
    tariff: Tariff,
    wear_rate: int,
    rules: Sequence[Rule] = RULES,
) -> Comparison:
    training, others = split(homes)
    if home.scheme is None:
        # Without a solar scheme nothing may be sent to the grid.
        rules = [rule for rule in rules if not rule.export]

    if all(rule.battery for rule in rules):
        raise ValueError("a rule without a battery is needed to compare with")

    @cache
    def run(rule: Rule, one: HomeYear) -> Kept:
        done = simulate(one, battery if rule.battery else NO_BATTERY, home.solar_w, rule)
        return Kept(
            tuple(done.months(tariff)), done.discharged_wh, done.missed_car_wh, sum(done.unserved)
        )

    readings = []
    for way, choices in ways(home, tariff, homes[0].start.date()):

        @cache
        def cost(rule: Rule, one: HomeYear, way: Home = way, choices: Choices = choices) -> int:
            kept = run(rule, one)
            bills = year(kept.months, way, tariff, choices).total
            wear = wear_cost(kept.discharged_wh, wear_rate)
            return bills + wear + missed_car_cost(kept.missed_car_wh)

        tuned = list(tune(training, cost, rules).values())
        measured = []
        for rule in tuned:
            kept = [run(rule, one) for one in others]
            measured.append(
                Measured(
                    rule,
                    sum(cost(rule, one) for one in others) // len(others),
                    sum(one.missed_car_wh for one in kept) // len(kept),
                    sum(one.unserved_wh for one in kept) // len(kept),
                )
            )
        ranked = sorted(tuned, key=lambda rule: sum(cost(rule, one) for one in training))
        without = next(rule.name for rule in ranked if not rule.battery)
        readings.append(Reading(way, choices, tuple(measured), without, ranked[0].name))
    made_up = {part for one in homes for part in one.simulated}
    return Comparison(
        tuple(readings),
        tuple(sorted(made_up)),
        caveats(home, battery, tariff, homes[0].minutes, wear_rate),
    )


def caveats(
    home: Home, battery: Battery, tariff: Tariff, minutes: int, wear_rate: int
) -> tuple[str, ...]:
    """What a reader must know before using a comparison."""
    said = [
        f"One home: {home.contract_w / 1000:g} kW connected load, {home.solar_w / 1000:g} kW of "
        f"solar, a battery of {battery.capacity_wh / 1000:g} kWh and "
        f"{battery.power_w / 1000:g} kW.",
        f"The battery keeps {battery.into / 10:g}% on the way in and {battery.out_of / 10:g}% on "
        f"the way out. Wear is Rs {wear_rate / SCALE:g} for each kWh it gives.",
        f"Energy that a car misses costs Rs {MISSED_CAR_RATE // SCALE} a kWh. "
        "That is our assumption.",
    ]
    said += [
        f"Not in the bills, and it could change the answer: {gap.item}."
        for gap in tariff.missing
        if gap.could_change_answer and home.contract_w > (gap.above_load_kw or 0) * 1000
    ]
    states = {scheme.status.state for scheme in tariff.solar} - {"in_force"}
    said += [f"The solar rules are {state.replace('_', ' ')}." for state in sorted(states)]
    own = next((s for s in tariff.solar if s.id == home.scheme), None)
    said += [
        f"The home could choose another scheme, and the answer can differ there: {scheme.name}."
        for scheme in tariff.solar
        if own and scheme.kind != own.kind
    ]
    if isinstance(tariff.fixed, FixedByDemand):
        said.append(
            f"The demand charge uses averages over {minutes} minutes. Shorter peaks are missed."
        )
    return tuple(said)


def example_home(tariff: Tariff, scheme: str | None = None) -> Home:
    """A home with 3 kW of solar that is billed by time of day where the tariff allows it."""
    scheme = scheme or (tariff.solar[0].id if tariff.solar else None)
    return replace(
        Home("three_phase", 5000, on_time_of_day=True), solar_w=3000 if scheme else 0, scheme=scheme
    )
