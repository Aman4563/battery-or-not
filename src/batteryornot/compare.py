"""Compare simple rules on one tariff, under every way its solar rules can be read.

Each rule's settings, and the rule to use, are chosen on training homes. The cost is then measured
on other homes.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from functools import cache, partial
from hashlib import sha256

from batteryornot.bill import Choices, Home, ways, year
from batteryornot.home import NO_BATTERY, Battery, HomeYear
from batteryornot.meter import Readings
from batteryornot.rules import DO_NOTHING, RULES, Rule, total_cost, tune
from batteryornot.sim import Run, simulate, wear_cost
from batteryornot.tariff import FixedByDemand, Tariff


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
    paise: int | None
    """Bills plus wear. None if the rule left a car with less than charging at once would."""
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
    def battery_saves(self) -> int | None:
        """The cost without a battery less the cost of the best rule, in paise. The battery's price
        is not in it. None if either rule was refused.
        """
        without, best = self[self.without].paise, self[self.best].paise
        return None if without is None or best is None else without - best


@dataclass(frozen=True)
class Comparison:
    readings: tuple[Reading, ...]
    simulated: tuple[str, ...]
    """What was made up. If this isn't empty, the figures say nothing about real homes."""
    caveats: tuple[str, ...] = ()

    @property
    def agree(self) -> bool:
        """Whether a battery lowers the yearly cost under every reading, or under none."""
        saves = [reading.battery_saves for reading in self.readings]
        return None not in saves and len({(s or 0) > 0 for s in saves}) == 1


def compare(
    homes: Sequence[HomeYear],
    home: Home,
    battery: Battery,
    tariff: Tariff,
    wear_rate: int,
    rules: Sequence[Rule] = RULES,
) -> Comparison:
    training, others = split(homes)
    if DO_NOTHING not in rules:
        rules = (DO_NOTHING, *rules)

    @cache
    def run(rule: Rule, one: HomeYear) -> tuple[Run, list[Readings]]:
        done = simulate(one, battery if rule.battery else NO_BATTERY, home.solar_w, rule)
        return done, done.months(tariff)

    readings = []
    for way, choices in ways(home, tariff, homes[0].start.date()):

        @cache
        def cost(
            rule: Rule, one: HomeYear, way: Home = way, choices: Choices = choices
        ) -> int | None:
            done, months = run(rule, one)
            if done.missed_car_wh > run(DO_NOTHING, one)[0].missed_car_wh:
                return None
            return year(months, way, tariff, choices).total + wear_cost(done, wear_rate)

        tuned = list(tune(training, cost, rules).values())
        measured = []
        for rule in tuned:
            costs = [cost(rule, one) for one in others]
            paise = [c for c in costs if c is not None]
            runs = [run(rule, one)[0] for one in others]
            measured.append(
                Measured(
                    rule,
                    sum(paise) // len(paise) if len(paise) == len(costs) else None,
                    sum(r.missed_car_wh for r in runs) // len(runs),
                    sum(sum(r.unserved) for r in runs) // len(runs),
                )
            )
        total = partial(total_cost, homes=training, cost=cost)
        without = min((rule for rule in tuned if not rule.battery), key=total).name
        best = min(tuned, key=total).name
        readings.append(Reading(way, choices, tuple(measured), without, best))
    made_up = {part for one in homes for part in one.simulated}
    return Comparison(
        tuple(readings), tuple(sorted(made_up)), caveats(home, battery, tariff, homes[0].minutes)
    )


def caveats(home: Home, battery: Battery, tariff: Tariff, minutes: int) -> tuple[str, ...]:
    """What a reader must know before using a comparison."""
    said = [
        f"One home: {home.contract_w / 1000:g} kW connected load, {home.solar_w / 1000:g} kW of "
        f"solar, a battery of {battery.capacity_wh / 1000:g} kWh and {battery.power_w / 1000:g} kW."
    ]
    said += [
        f"Not in the bills, and it could change the answer: {gap.item}."
        for gap in tariff.missing
        if gap.could_change_answer and home.contract_w > (gap.above_load_kw or 0) * 1000
    ]
    if any(s.status.state != "in_force" for s in tariff.solar):
        said.append("The solar rules are in dispute.")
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
