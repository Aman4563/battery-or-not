from dataclasses import replace
from datetime import date

import pytest
from typer.testing import CliRunner

from batteryornot import rules
from batteryornot.bill import Choices, Home
from batteryornot.cli import app, show
from batteryornot.compare import Comparison, Reading, compare, example_home, split
from batteryornot.home import Battery, HomeYear, simulated_home
from batteryornot.rules import DO_NOTHING, RULES, STORE_SUN, Rule, choices, tune
from batteryornot.tariff import load, tariff_ids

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


def test_hours_are_chosen_on_the_training_homes_only() -> None:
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


def test_changing_the_other_homes_never_changes_the_chosen_hours() -> None:
    tariff, made = load("bihar-ds2"), homes(4)
    training, _ = split(made)
    kept = {home.id for home in training}
    changed = [h if h.id in kept else replace(h, load=tuple(w * 3 for w in h.load)) for h in made]
    home, battery = example_home(tariff), Battery(5000, 2500)
    first = compare(made, home, battery, tariff, 40_000)
    second = compare(changed, home, battery, tariff, 40_000)
    assert [r.rules for r in first.readings] == [r.rules for r in second.readings]
    assert [r.paise for r in first.readings] != [r.paise for r in second.readings]
    assert first.simulated == ("car sessions", "household use")


def test_only_battery_rules_have_settings_to_try() -> None:
    assert choices(DO_NOTHING) == [DO_NOTHING]
    assert choices(STORE_SUN) == [STORE_SUN]
    assert len(choices(rules.EXPORT_AT_PEAK)) == len(rules.EVENINGS)
    assert len(choices(rules.FILL_WHEN_CHEAP)) == len(rules.EVENINGS) * len(rules.FILLS)


@pytest.mark.parametrize("tariff_id", tariff_ids())
def test_every_tariff_can_be_compared(tariff_id: str) -> None:
    tariff = load(tariff_id)
    result = compare(homes(2, 30), example_home(tariff), Battery(5000, 2500), tariff, 40_000)
    assert {r.home.scheme for r in result.readings} == {
        s.id for s in tariff.solar if s.kind == "net_metering"
    }
    for reading in result.readings:
        assert set(reading.paise) == {rule.name for rule in RULES}
        without = min(reading.paise["do nothing"], reading.paise["charge the car later"])
        with_one = min(
            paise for name, paise in reading.paise.items() if reading.rules[name].battery
        )
        assert reading.battery_saves == without - with_one


def comparison(*saves: int) -> Comparison:
    home = Home("single_phase", 3000, 3000, "any")
    readings = tuple(Reading(home, Choices(), {}, {"do nothing": 5}, amount) for amount in saves)
    return Comparison(readings, ("household use",))


@pytest.mark.parametrize(
    ("saves", "agree"), [((5, 9), True), ((-5, 0), True), ((5, -1), False), ((5, 0), False)]
)
def test_readings_agree_only_if_all_point_the_same_way(saves: tuple[int, ...], agree: bool) -> None:
    assert comparison(*saves).agree == agree


def test_the_output_says_what_is_made_up_and_what_depends(
    capsys: pytest.CaptureFixture[str],
) -> None:
    show(comparison(500, -500))
    text = capsys.readouterr().out
    assert text.startswith("SIMULATED: household use.")
    assert "It depends on the reading" in text
    show(comparison(500, 700))
    assert "It depends" not in capsys.readouterr().out


def test_compare_needs_a_known_tariff_and_the_weather(
    tmp_path: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(str(tmp_path))
    result = CliRunner().invoke(app, ["compare", "bihar-ds2"])
    assert result.exit_code == 1
    assert "batteryornot weather" in result.output
    assert CliRunner().invoke(app, ["compare", "nowhere"]).exit_code == 2
