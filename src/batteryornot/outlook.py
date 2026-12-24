"""What a schedule costs if a forecast comes true: the simulator runs it, and the bills price it."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta

from batteryornot.bill import Bank, Choices, Home, next_month, year
from batteryornot.home import Battery, HomeYear, Session
from batteryornot.meter import Step, read_meter
from batteryornot.rules import DO_NOTHING
from batteryornot.sim import (
    Action,
    Controller,
    Run,
    View,
    missed_car_cost,
    simulate,
    wear_cost,
)
from batteryornot.steps import Ahead, CarStay, month_of
from batteryornot.tariff import SCALE, Tariff

Schedule = Mapping[datetime, Action]


@dataclass(frozen=True)
class Setting:
    """What stays the same for a home."""

    home: Home
    tariff: Tariff
    battery: Battery
    wear: float
    """Rupees for each kWh that the battery gives."""
    choices: Choices = field(default_factory=Choices)


@dataclass(frozen=True)
class Worth:
    """What is left at the end of a plan is worth, in rupees for each kWh."""

    stored: float
    units: float


@dataclass(frozen=True)
class Priced:
    spent: float
    """Rupees for bills, wear and missed car energy, less credit that is left at the end. Energy
    left in the battery counts for nothing.
    """
    units: float
    """Solar units left in the bank at the end."""
    worth: float
    """Rupees that each of them is taken to be worth."""
    run: Run

    @property
    def rupees(self) -> float:
        return self.spent - self.units * self.worth

    def no_dearer(self, other: "Priced") -> bool:
        """Units that this plan leaves over and the other one doesn't count for nothing here. Units
        that it uses up and the other one leaves over cost it their worth. So what is left at the
        end can't make a plan look cheaper.
        """
        used_up = max(other.units - self.units, 0.0)
        return self.spent + used_up * self.worth <= other.spent

    @property
    def schedule(self) -> Schedule:
        """What was done, and not only asked for. So it costs the same when it is priced again."""
        return {step.start: Action(step.battery_wh, step.car_wh) for step in self.run.steps}


@dataclass(frozen=True)
class Follow:
    """Carries out a schedule, and does nothing in steps that it doesn't cover."""

    schedule: Schedule
    may_sell: bool

    def decide(self, view: View) -> Action:
        asked = self.schedule.get(view.now)
        if asked is None:
            return DO_NOTHING.decide(view)
        if self.may_sell or asked.battery_wh >= 0:
            return asked
        # The home may use less than was expected. What the battery gives must still stay in it.
        car = min(max(asked.car_wh, view.car.must_wh), view.car.most_wh) if view.car else 0
        short = max(view.load_wh + car - view.solar_wh, 0)
        return replace(asked, battery_wh=max(asked.battery_wh, -short))


class Outlook:
    """The steps from now to the end of a billing month, as they are known now."""

    def __init__(
        self,
        setting: Setting,
        view: View,
        steps: Sequence[Ahead],
        stays: Sequence[CarStay],
        so_far: Sequence[Step],
        bank: Bank,
        worth: Worth,
    ) -> None:
        self.setting, self.view, self.steps, self.stays = setting, view, steps, stays
        self.so_far, self.bank, self.worth = so_far, bank, worth
        self.home = HomeYear(
            "expected",
            view.now,
            view.minutes,
            tuple(wh(step.load) for step in steps),
            tuple(wh(step.solar) for step in steps),
            tuple(Session(stay.arrive, stay.leave, wh(stay.need)) for stay in stays),
            tuple(step.grid for step in steps),
            ("everything",),
        )

    def follow(self, schedule: Schedule) -> Priced:
        return self.price(Follow(schedule, self.setting.home.scheme is not None))

    def price(self, controller: Controller) -> Priced:
        setting, view = self.setting, self.view
        run = simulate(
            self.home,
            setting.battery,
            1000,
            controller,
            stored=view.stored_wh,
            taken=view.month_taken_wh,
            sent=view.month_sent_wh,
        )
        months: dict[date, list[Step]] = {month_of(view.now): list(self.so_far)}
        for step in run.meter():
            months.setdefault(month_of(step.start), []).append(step)
        bills = year(
            [read_meter(whole_month(steps), setting.tariff) for steps in months.values()],
            setting.home,
            setting.tariff,
            setting.choices,
            self.bank,
        )
        spent = bills.total + wear_cost(run.discharged_wh, round(setting.wear * SCALE))
        spent += missed_car_cost(run.missed_car_wh) - bills.bank.paise
        return Priced(spent / 100, bills.bank.wh / 1000, self.worth.units, run)


def wh(kwh: float) -> int:
    return round(kwh * 1000)


def whole_month(steps: list[Step]) -> list[Step]:
    """A forecast may end before the month does. Nothing is used after it."""
    minutes = steps[-1].minutes
    at = steps[-1].start + timedelta(minutes=minutes)
    end = datetime.combine(next_month(month_of(steps[0].start)), datetime.min.time())
    while at < end:
        steps.append(Step(at, minutes, 0, 0, 0))
        at += timedelta(minutes=minutes)
    return steps
