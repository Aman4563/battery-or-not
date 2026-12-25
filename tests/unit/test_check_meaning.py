"""The two calculations that the look at the meters' time leans on. All numbers here are made up."""

import runpy
from math import sin, tau
from pathlib import Path
from random import Random

import pytest

SCRIPT = runpy.run_path(str(Path(__file__).resolve().parents[2] / "scripts" / "check_meaning.py"))
largest_rises, fits = SCRIPT["largest_rises"], SCRIPT["fits"]


def test_the_largest_rise_is_found_and_then_the_next_one() -> None:
    noise = Random(1)
    day = {slot: 50 + noise.uniform(-0.02, 0.02) for slot in range(480)}
    for slot, change in {100: -0.1, 101: -0.1, 106: 0.1, 107: 0.1}.items():
        day[slot] += change
    for slot, change in {416: -0.3, 417: -0.3, 422: 0.25, 423: 0.25}.items():
        day[slot] += change
    del day[417]
    assert largest_rises(day) == [416, 100]


@pytest.mark.parametrize("late", [-110, -7, 0, 1, 110])
def test_a_shift_between_two_days_is_found_with_its_sign(late: int) -> None:
    noise = Random(2)
    day = [sin(tau * slot / 480) + 0.5 * sin(5 * tau * slot / 480) for slot in range(480)]
    moved = [day[(slot - late) % 480] + noise.uniform(-0.05, 0.05) for slot in range(480)]
    found = fits(moved, day)
    assert max(found, key=found.get) == late
    assert found[late] > 0.98
