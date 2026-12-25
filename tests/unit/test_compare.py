from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest
from typer.testing import CliRunner

from batteryornot import rules
from batteryornot.bill import Choices, Home
from batteryornot.cli import app, show
from batteryornot.compare import (
    Comparison,
    Measured,
    Reading,
    caveats,
    compare,
    example_home,
    split,
)
from batteryornot.home import NO_BATTERY, Battery, HomeYear, Session, simulated_home
from batteryornot.rules import DO_NOTHING, RULES, STORE_SUN, Rule, tune
from batteryornot.sim import score, simulate
from batteryornot.tariff import Tariff, load, tariff_ids

DAYS = 61
SUN = [0] * 7 + [100, 300, 500, 650, 700, 650, 500, 300, 100] + [0] * 8


def homes(count: int, days: int = DAYS) -> list[HomeYear]:
    sun, air = SUN * days, [30.0] * (24 * days)
    return [simulated_home(f"{i}", date(2026, 4, 1), sun, air) for i in range(count)]


def test_the_split_depends_only_on_names() -> None:
    made = homes(9, 1)
    training, others = split(made)
    assert (len(training), len(others)) == (4, 5)
    assert not {h.id for h in training} & {h.id for h in others}
    assert split(made[::-1]) == (training, others)
    changed = [replace(h, load=tuple(1 for _ in h.load)) for h in made]
    assert [h.id for h in split(changed)[0]] == [h.id for h in training]
    with pytest.raises(ValueError, match="its own name"):
        split([made[0], made[0]])


def test_settings_are_chosen_on_the_training_homes_only() -> None:
    training, others = split(homes(6, 1))
    asked = set()

    def cost(rule: Rule, home: HomeYear) -> int:
        asked.add(home.id)
        return 0 if rule.give == rules.EVENINGS[4] else 1

    found = tune(training, cost)
    assert asked == {home.id for home in training}
    assert not asked & {home.id for home in others}
    assert found["save the battery for the evening"].give == rules.EVENINGS[4]
    assert set(found) == {rule.name for rule in RULES}
    with pytest.raises(ValueError, match="no training homes"):
        tune([], cost)


def test_the_car_and_the_battery_are_tuned_together_for_each_rule() -> None:
    late, early = rules.EVENINGS[7], rules.EVENINGS[0]

    def cost(rule: Rule, home: HomeYear) -> int:
        if not rule.battery:
            return 5 if rule.car_from == 0 else 9
        if rule.export:
            return 1 if rule.car_from == 120 else 9
        # Neither change helps alone. Only both together do.
        both = rule.car_from == 23 * 60 and rule.give == late
        return 1 if both else 5 if rule.car_from is None and rule.give == early else 9

    found = tune(homes(1, 1), cost)
    assert found["charge the car later"].car_from == 0
    assert found["export in the evening"].car_from == 120
    save = found["save the battery for the evening"]
    assert (save.car_from, save.give) == (23 * 60, late)


def test_tuning_goes_round_again_until_nothing_gets_cheaper() -> None:
    """The best hours change once the battery stops feeding the car."""
    late, early = rules.EVENINGS[7], rules.EVENINGS[0]

    def cost(rule: Rule, home: HomeYear) -> int:
        if rule.feeds_car:
            return 5 if rule.give == early else 9
        return 4 if rule.give == early else 1 if rule.give == late else 9

    save = tune(homes(1, 1), cost)["save the battery for the evening"]
    assert (save.feeds_car, save.give) == (False, late)


def test_every_other_setting_is_tuned_too() -> None:
    wanted = {
        "spread_car": True,
        "draw_most_w": 3000,
        "feeds_car": False,
        "fill_to_percent": 25,
        "units": 400,
        "net_units": True,
    }

    def cost(rule: Rule, home: HomeYear) -> int:
        return sum(getattr(rule, name) != value for name, value in wanted.items())

    found = tune(homes(1, 1), cost)
    assert cost(found["watch the month's units"], homes(1, 1)[0]) == 0
    assert found["store spare sun"].draw_most_w == 3000
    assert found["store spare sun"].units is None
    assert found["do nothing"] == DO_NOTHING


FEW = (DO_NOTHING, STORE_SUN, rules.CAR_LATER)
HOME_BATTERY = Battery(5000, 2500)


def test_changing_the_other_homes_never_changes_what_is_chosen() -> None:
    tariff, made = load("bihar-ds2"), homes(4)
    training, _ = split(made)
    kept = {home.id for home in training}
    changed = [h if h.id in kept else replace(h, load=tuple(w * 3 for w in h.load)) for h in made]
    home = example_home(tariff)
    first = compare(made, home, HOME_BATTERY, tariff, 40_000, FEW)
    second = compare(changed, home, HOME_BATTERY, tariff, 40_000, FEW)
    for a, b in zip(first.readings, second.readings, strict=True):
        assert [m.rule for m in a.rules] == [m.rule for m in b.rules]
        assert (a.without, a.best) == (b.without, b.best)
        assert [m.paise for m in a.rules] != [m.paise for m in b.rules]
    assert first.simulated == ("car sessions", "household use")


def test_the_rule_is_chosen_on_training_homes_even_if_another_does_better_elsewhere() -> None:
    """The training home never uses its battery well, and the other home would."""
    tariff = load("kerala-lt1")
    made = homes(2)
    training, others = split(made)
    # Sun for the training home only by day, when it uses it all. The other home has it to spare.
    busy = replace(training[0], load=tuple(4000 for _ in training[0].load), cars=())
    idle = replace(
        others[0], load=tuple(3000 if i % 24 >= 18 else 0 for i in range(len(busy.load))), cars=()
    )
    home = example_home(tariff, "kerala-2025-net-billing")
    [reading] = compare([busy, idle], home, HOME_BATTERY, tariff, 0, FEW).readings
    assert not reading[reading.best].rule.battery
    stored, chosen = reading["store spare sun"].paise, reading[reading.best].paise
    assert stored is not None and chosen is not None and stored < chosen
    assert reading.battery_saves == 0


def test_a_comparison_needs_a_rule_without_a_battery() -> None:
    tariff = load("bihar-ds2")
    for some in ((STORE_SUN,), ()):
        with pytest.raises(ValueError, match="a rule without a battery is needed"):
            compare(homes(2, 1), example_home(tariff), HOME_BATTERY, tariff, 40_000, some)


def test_the_comparison_adds_up() -> None:
    tariff, made = load("bihar-ds2"), homes(4)
    home = example_home(tariff)
    result = compare(made, home, HOME_BATTERY, tariff, 40_000, FEW)
    _, others = split(made)
    for reading in result.readings:
        rule = reading["store spare sun"].rule
        runs = [simulate(one, HOME_BATTERY, 3000, rule) for one in others]
        costs = [score(run, reading.home, tariff, 40_000, reading.choices).total for run in runs]
        assert reading["store spare sun"].paise == sum(costs) // 2


@pytest.mark.parametrize("tariff_id", tariff_ids())
def test_every_tariff_can_be_compared(tariff_id: str) -> None:
    tariff = load(tariff_id)
    some = (DO_NOTHING, STORE_SUN, rules.EXPORT_AT_PEAK)
    result = compare(homes(2, 30), example_home(tariff), HOME_BATTERY, tariff, 40_000, some)
    assert {r.home.scheme for r in result.readings} == {
        s.id for s in tariff.solar if s.kind == "net_metering"
    }
    for reading in result.readings:
        assert {m.rule.name for m in reading.rules} == {rule.name for rule in some}


def test_energy_that_the_car_misses_is_priced_and_shown() -> None:
    tariff = load("bihar-ds2")
    made = [replace(h, cars=(Session(18, 30, 9000),)) for h in homes(2, 30)]
    # Whoever waits for the last hours loses them to a cut.
    made = [replace(h, grid=(*h.grid[:26], *[False] * 4, *h.grid[30:])) for h in made]
    waits = replace(rules.CAR_LATER, name="waits", car_from=120)
    home = example_home(tariff)
    _, [other] = split(made)
    result = compare(made, home, HOME_BATTERY, tariff, 40_000, (DO_NOTHING, waits))
    for reading in result.readings:
        # Waiting has the lowest bill, but the 9 kWh it misses cost Rs 225.
        assert reading["waits"].rule.car_from != 120
        assert reading["waits"].missed_car_wh == 0
        assert reading["do nothing"].unserved_wh == sum(other.load[26:30])
        paise = {}
        for rule in (waits, reading["waits"].rule):
            run = simulate(other, NO_BATTERY, 3000, rule)
            paise[rule] = score(run, reading.home, tariff, 40_000, reading.choices)
        assert paise[waits].missed_car_paise == 22_500
        assert paise[waits].bill.total < paise[reading["waits"].rule].bill.total
        assert reading["waits"].paise == paise[reading["waits"].rule].total


@pytest.mark.parametrize("tariff_id", tariff_ids())
def test_a_home_without_solar_can_be_compared(tariff_id: str) -> None:
    tariff = load(tariff_id)
    home = Home("three_phase", 5000, on_time_of_day=True)
    some = (DO_NOTHING, STORE_SUN, rules.EXPORT_AT_PEAK, rules.FILL_AND_EXPORT)
    result = compare(homes(2, 30), home, HOME_BATTERY, tariff, 40_000, some)
    for reading in result.readings:
        # Without a scheme the grid takes nothing back, so the rules that export are left out.
        assert [m.rule.name for m in reading.rules] == ["do nothing", "store spare sun"]


HOME = Home("single_phase", 3000, 3000, "any")


def reading(saves: int) -> Reading:
    measured = (
        Measured(DO_NOTHING, 100_000, 0, 0),
        Measured(STORE_SUN, 100_000 - saves, 1500, 2500),
    )
    return Reading(HOME, Choices(), measured, DO_NOTHING.name, STORE_SUN.name)


def comparison(*saves: int) -> Comparison:
    return Comparison(tuple(map(reading, saves)), ("household use",), ("A caveat.",))


@pytest.mark.parametrize(
    ("saves", "agree"), [((5, 9), True), ((-5, 0), True), ((5, -1), False), ((5, 0), False)]
)
def test_readings_agree_only_if_all_point_the_same_way(saves: tuple[int, ...], agree: bool) -> None:
    assert [r.battery_saves for r in comparison(*saves).readings] == list(saves)
    assert comparison(*saves).agree == agree


def test_the_output_says_what_is_made_up_and_what_depends(
    capsys: pytest.CaptureFixture[str],
) -> None:
    show(comparison(50_000, -20_000))
    text = capsys.readouterr().out
    assert text.startswith("SIMULATED: household use.")
    assert "- A caveat." in text
    assert "It depends on the reading" in text
    lines = [" ".join(line.split()) for line in text.splitlines()]
    assert [line for line in lines if line.startswith("the battery saves")] == [
        "the battery saves 500",
        "the battery saves -200",
    ]
    assert "the car missed 1.5 kWh, and 2.5 kWh of use had no power" in lines
    assert "the car missed 0.0 kWh, and 0.0 kWh of use had no power" in lines
    show(comparison(500, 700))
    assert "It depends" not in capsys.readouterr().out


def test_caveats_name_what_could_change_the_answer() -> None:
    said = {}
    for tariff_id in tariff_ids():
        tariff = load(tariff_id)
        said[tariff_id] = " ".join(caveats(example_home(tariff), HOME_BATTERY, tariff, 60, 40_000))
        assert "3 kW of solar, a battery of 5 kWh and 2.5 kW" in said[tariff_id]
    assert "subsidy" in said["bihar-ds2"]
    assert "averages over 60 minutes" in said["bihar-ds2"]
    assert "averages" not in said["kerala-lt1"]
    assert "solar rules are disputed" in said["kerala-lt1"]
    assert "solar rules are unclear" in said["bihar-ds2"]
    assert "solar rules" not in said["maharashtra-lt1b"]
    for text in said.values():
        assert "95% on the way in and 95% on the way out. Wear is Rs 4 for" in text
        assert "misses costs Rs 25 a kWh. That is our assumption." in text
    assert "Net billing" in said["kerala-lt1"] or "net billing" in said["kerala-lt1"]


def test_caveats_leave_out_a_charge_above_a_load_that_the_home_does_not_have() -> None:
    tariff = load("maharashtra-lt1b")
    for contract_w, named in ((5000, False), (12_000, True)):
        home = Home("three_phase", contract_w, 3000, "maharashtra-2019-net-metering")
        said = " ".join(caveats(home, HOME_BATTERY, tariff, 60, 40_000))
        assert ("grid support charge" in said) == named


def test_the_command_passes_on_what_it_was_asked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".cache/solar").mkdir(parents=True)
    (tmp_path / ".cache/solar/kerala.json").write_text("{}")
    asked: list[tuple[Home, Battery, int, int]] = []

    def fake(
        made: list[HomeYear], home: Home, battery: Battery, tariff: Tariff, wear: int
    ) -> Comparison:
        asked.append((home, battery, wear, len(made)))
        return comparison(100)

    monkeypatch.setattr("batteryornot.cli.read_power", lambda _: (None, []))
    monkeypatch.setattr("batteryornot.cli.sun_year", lambda *_: (SUN * 365, [30.0] * 8760))
    monkeypatch.setattr("batteryornot.cli.compare", fake)
    billing = "kerala-2025-net-billing"
    command = ["compare", "kerala-lt1", "--homes", "3", "--wear", "2.5", "--scheme", billing]
    result = CliRunner().invoke(app, command)
    assert result.exit_code == 0, result.output
    [(home, battery, wear, count)] = asked
    assert (home.scheme, battery, count) == (billing, HOME_BATTERY, 3)
    # Rs 2.50 for each kWh, in ten-thousandths of a rupee.
    assert wear == 25_000
    assert "NASA POWER, Kochi, the year from April 2020" in result.output
    assert CliRunner().invoke(app, ["compare", "kerala-lt1", "--scheme", "x"]).exit_code == 2


def test_settings_are_told_in_words() -> None:
    told = replace(
        rules.WATCH_UNITS, car_from=0, spread_car=True, draw_most_w=2500, feeds_car=False
    )
    assert told.settings == (
        "car waits from 17:00 to 00:00, car charged evenly, grid draw held under 2.5 kW, battery "
        "serves 17:00 to 22:00, battery never feeds the car, fills to 100% from 09:00 to 17:00, "
        "watches for 250 units a month"
    )
    assert DO_NOTHING.settings == "no settings"


def test_compare_needs_a_known_tariff_and_the_weather(
    tmp_path: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(str(tmp_path))
    result = CliRunner().invoke(app, ["compare", "bihar-ds2"])
    assert result.exit_code == 1
    assert "batteryornot weather" in result.output
    assert CliRunner().invoke(app, ["compare", "nowhere"]).exit_code == 2
