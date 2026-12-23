"""Compare simple rules on one tariff, under every way its solar rules can be read.

Each rule's hours are chosen on training homes. Its cost is then measured on other homes.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from functools import cache
from hashlib import sha256

from batteryornot.bill import Choices, Home, ways
from batteryornot.home import NO_BATTERY, Battery, HomeYear
from batteryornot.rules import RULES, Rule, tune
from batteryornot.sim import Run, score, simulate
from batteryornot.tariff import Tariff


def split(homes: Sequence[HomeYear]) -> tuple[list[HomeYear], list[HomeYear]]:
    """Half for choosing the hours and half for measuring. The name alone decides the side."""
    if len({home.id for home in homes}) != len(homes) or len(homes) < 2:
        raise ValueError("at least two homes are needed, each with its own name")
    ordered = sorted(homes, key=lambda home: sha256(home.id.encode()).hexdigest())
    half = len(ordered) // 2
    return ordered[:half], ordered[half:]


@dataclass(frozen=True)
class Reading:
    """The result under one way to read the rules."""

    home: Home
    choices: Choices
    rules: dict[str, Rule]
    """Each rule with the hours chosen on the training homes."""
    paise: dict[str, int]
    """Average yearly cost of each rule on the other homes: bills plus wear."""
    battery_saves: int
    """The best rule without a battery, less the best rule with one. The battery's price is not in
    it.
    """


@dataclass(frozen=True)
class Comparison:
    readings: tuple[Reading, ...]
    simulated: tuple[str, ...]
    """What was made up. If this isn't empty, the figures say nothing about real homes."""

    @property
    def agree(self) -> bool:
        """Whether a battery lowers the yearly cost under every reading, or under none."""
        return len({reading.battery_saves > 0 for reading in self.readings}) == 1


def compare(
    homes: Sequence[HomeYear],
    home: Home,
    battery: Battery,
    tariff: Tariff,
    wear_rate: int,
) -> Comparison:
    training, others = split(homes)

    @cache
    def run(rule: Rule, one: HomeYear) -> Run:
        return simulate(one, battery if rule.battery else NO_BATTERY, home.solar_w, rule)

    readings = []
    for way, choices in ways(home, tariff, homes[0].start.date()):

        def cost(rule: Rule, one: HomeYear, way: Home = way, choices: Choices = choices) -> int:
            return score(run(rule, one), way, tariff, wear_rate, choices).total

        rules = tune(training, cost, RULES)
        paise = {
            name: sum(cost(rule, one) for one in others) // len(others)
            for name, rule in rules.items()
        }
        without = min(paise[name] for name, rule in rules.items() if not rule.battery)
        with_one = min(paise[name] for name, rule in rules.items() if rule.battery)
        readings.append(Reading(way, choices, rules, paise, without - with_one))
    made_up = {part for one in homes for part in one.simulated}
    return Comparison(tuple(readings), tuple(sorted(made_up)))


def example_home(tariff: Tariff) -> Home:
    """A home with 3 kW of solar that is billed by time of day where the tariff allows it."""
    scheme = tariff.solar[0].id if tariff.solar else None
    return replace(
        Home("three_phase", 5000, on_time_of_day=True), solar_w=3000 if scheme else 0, scheme=scheme
    )
