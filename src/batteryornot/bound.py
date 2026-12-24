"""The least that a home could have paid, whatever controls its battery and its car.

It is the planner's problem with two changes. It knows the whole future. And it may do a little more
than the simulator allows, never less. So no controller can have a lower score in `simulate` for
that home, tariff and time. As there, the battery starts empty.
"""

from dataclasses import dataclass
from datetime import timedelta

from batteryornot.equations import Carried
from batteryornot.home import HomeYear, Session
from batteryornot.outlook import Setting, Worth
from batteryornot.planner import ROUNDING, Claim, build
from batteryornot.sim import CAR_W
from batteryornot.solver import Lin
from batteryornot.steps import Ahead, CarStay

NODES = 2000
LOWER_BOUND = Claim(
    "No controller, whatever it knows, can have a lower real bill plus wear for that home, tariff "
    "and period.",
    "Not that any controller could reach it.",
)


@dataclass(frozen=True)
class Bound:
    rupees: float
    """No score is below this: bills, wear and missed car energy."""
    found: float
    """The best plan that the solver found. The true least lies between the two."""
    complete: bool
    """Whether the solver finished. If not, `rupees` is the limit that it had proven."""

    @property
    def claim(self) -> Claim:
        return LOWER_BOUND


def lower_bound(home: HomeYear, setting: Setting, *, nodes: int = NODES) -> Bound:
    """Months are solved together, since units, credit and stored energy pass between them."""
    steps = [
        Ahead(
            home.start + timedelta(minutes=home.minutes * i),
            home.minutes,
            load / 1000,
            (sun * setting.home.solar_w // 1000) / 1000,
            grid,
        )
        for i, (load, sun, grid) in enumerate(zip(home.load, home.sun, home.grid, strict=True))
    ]
    stays = [
        CarStay(car.arrive, car.leave, car.need_wh / 1000, _least(home, car)) for car in home.cars
    ]
    nothing = Worth(stored=0.0, units=0.0)
    built = build(setting, steps, stays, Lin(), Carried(), {}, nothing, clear=0.0, loose=True)
    found = built.problem.solve(nodes=nodes, gap=0.01)
    months = len(built.months)
    return Bound(found.bound - ROUNDING * months, found.cost, found.complete)


def _least(home: HomeYear, car: Session) -> float:
    """What the simulator puts into the car, in kWh, even if a controller never asks."""
    most, given = CAR_W * home.minutes // 60, 0
    for step in range(car.arrive, car.leave):
        must = max(car.need_wh - given - most * (car.leave - step - 1), 0)
        given += min(must, most) if home.grid[step] else 0
    return given / 1000
