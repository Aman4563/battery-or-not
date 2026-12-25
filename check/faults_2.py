"""Plant one fault at a time in this checkout, and name the tests that notice it. No amounts."""

import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ANSWER, YEARLY, BILL = (f"src/batteryornot/{name}.py" for name in ("answer", "yearly", "bill"))
RULES, SIM = "src/batteryornot/rules.py", "src/batteryornot/sim.py"
WEB = "web/src/engine/"
A = ["tests/unit/test_answer.py", "tests/unit/test_as_billed.py"]
Y = ["tests/unit/test_yearly.py"]
FILL = ["tests/unit/test_sim.py"]
BY_HAND, FULL = ["test/yearly_by_hand.test.ts"], ["test/full.test.ts"]
SAID = ["test/answer.test.ts", "test/answers.test.ts"]
HOMES = ["test/yearly_by_hand.test.ts", "test/yearly.test.ts"]

FAULTS = [
    # What the sentence promises.
    ("1 a near no is told from the highest surcharge", ANSWER,
     "here = _close(span, figures, near[0], ", "here = _close(span, figures, near[-1], ", A),
    ("1 how long an offer has to last counts on the surcharge", ANSWER,
     "_lasting(ends[0], span, capacity_wh)", "_lasting(kind, span, capacity_wh)", A),
    ("1 two ends with different prices are not told apart", ANSWER,
     'by_surcharge = shown[0] != shown[-1] or "depends" not in at_ends',
     'by_surcharge = at_ends[0] != at_ends[-1] or "depends" not in at_ends', A),
    ("1 a margin that only the surcharge breaks is not named", ANSWER,
     "by_surcharge = near[0] is None or near[0] >= ENOUGH", "by_surcharge = False", A),
    ("1 a price for each kWh counts on the surcharge", ANSWER,
     "(there, () if span.own else _turns(view, span, capacity_wh, max))",
     "(there, () if span.own else _turns(kind, span, capacity_wh, max))", A),
    ("2 power cuts are not passed on", YEARLY,
     "cuts=not all(home_year.grid)", "cuts=False", Y),
    ("2 the sentence leaves out the power cuts", ANSWER, "if results[0].cuts:", "if False:", A),
    ("3 hindsight stands beside a no as well", ANSWER,
     'None if figures == "no" else HINDSIGHT', "HINDSIGHT", A),
    # With what the battery is compared.
    ("4 runs with a battery stay on the home's own contract", YEARLY,
     "bills = year(one.months, way, tariff, choices)",
     "bills = year(one.months, own if one.rule.battery else way, tariff, choices)", Y),
    ("4 runs without a battery stay on the home's own contract", YEARLY,
     "bills = year(one.months, way, tariff, choices)",
     "bills = year(one.months, way if one.rule.battery else own, tariff, choices)", Y),
    ("4 a contract that costs more is taken as well", YEARLY,
     "if after >= before:", "if False:", Y),
    ("4 a contract that is one kW too big", BILL,
     "return ceil(peak_w * 100, 1000 * charge.excess_above_percent_of_contract) * 1000",
     "return ceil(peak_w * 100, 1000 * charge.excess_above_percent_of_contract) * 1000 + 1000", Y),
    ("4 one phase for more than 7 kW", YEARLY,
     "if too_big or not above_contract(", "if not above_contract(", Y),
    ("5 Bihar's last run serves only until 23:00", YEARLY,
     "give=(BIHAR.evening[0], BIHAR.cheap[0])", "give=BIHAR.evening", Y),
    ("6 the rule leaves out the loss", RULES,
     "wanted = ceil(room * 1000, view.into)", "wanted = room", FILL),
    ("6 the last charge is rounded down", SIM,
     "room = ceil((battery.capacity_wh - stored) * 1000, battery.into)",
     "room = (battery.capacity_wh - stored) * 1000 // battery.into", FILL),
    ("6 the planner rounds a charge to the nearest", "src/batteryornot/planner.py",
     "return math.ceil(kwh * 1000 - 0.001) if kwh > 0 else wh(kwh)", "return wh(kwh)",
     ["tests/unit/test_controller.py", "-k", "gets_full or counts_on or no_dearer_than_any_rule"]),
    # The same in the browser.
    ("browser 1 two ends with different prices are not told apart", WEB + "answer.ts",
     "by_surcharge = !same(shown[0], shown.at(-1)) || ",
     "by_surcharge = at_ends[0] !== at_ends.at(-1) || ", SAID),
    ("browser 1 how long an offer has to last counts on the surcharge", WEB + "answer.ts",
     "[lasting(ends[0]!, span, capacity_wh)]", "[lasting(ends.at(-1)!, span, capacity_wh)]", SAID),
    ("browser 2 power cuts are not passed on", WEB + "yearly.ts",
     "cuts: !home_year.grid.every(Boolean)", "cuts: false", BY_HAND),
    ("browser 4 runs with a battery stay on the home's own contract", WEB + "yearly.ts",
     "const { bills, total } = year(one.months, way, tariff, choices);",
     "const { bills, total } = year(one.months, one.rule.battery ? own : way, tariff, choices);",
     BY_HAND),
    ("browser 4 a contract that costs more is taken as well", WEB + "yearly.ts",
     "return found.every(({ before, after }) => after < before) ? found : stays;",
     "return found;", HOMES),
    ("browser 5 Bihar's last run serves only until 23:00", WEB + "yearly.ts",
     "{ give: [BIHAR.evening[0], BIHAR.cheap[0]] }", "{ give: BIHAR.evening }", HOMES),
    ("browser 6 the rule leaves out the loss", WEB + "rules.ts",
     "let wanted = ceil_of(room, 1000, view.into);", "let wanted = room;", FULL),
    ("browser 6 the last charge is rounded down", WEB + "sim.ts",
     "Math.min(power, ceil_of(battery.capacity_wh - stored, 1000, battery.into))",
     "Math.min(power, floor_of(battery.capacity_wh - stored, 1000, battery.into))", FULL),
    ("7 only uv is stopped", "web/test/python.ts",
     "if (!whole && python.pid) stop(python.pid);", "if (!whole) python.kill();",
     ["test/ends.test.ts"]),
]


def noticed(tests: list[str]) -> list[str]:
    if tests[0].startswith("tests/"):
        command = ["uv", "run", "--locked", "pytest", "-q", "-p", "no:cacheprovider", *tests]
        done = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=1500)
        return re.findall(r"^(?:FAILED|ERROR) \S+?::(\S+)", done.stdout, re.M)
    done = subprocess.run(
        ["node", "--test", *tests], cwd=ROOT / "web", capture_output=True, text=True, timeout=1500
    )
    return sorted(set(re.findall(r"^✖ (.+?) \(\d", done.stdout, re.M)))


def main() -> None:
    share, of = int(sys.argv[1]), int(sys.argv[2])
    missed = 0
    for name, path, old, new, tests in FAULTS[share::of]:
        file = ROOT / path
        text = file.read_text("utf-8")
        if text.count(old) != 1:
            print(f"{name}: the place was found {text.count(old)} times", flush=True)
            missed += 1
            continue
        begin = time.monotonic()
        file.write_text(text.replace(old, new), "utf-8")
        try:
            found = noticed(tests)
        finally:
            file.write_text(text, "utf-8")
        missed += not found
        took = f"{time.monotonic() - begin:.0f} s"
        print(f"{name} | {len(found)} noticed: {', '.join(found[:6]) or 'NONE'} | {took}", flush=True)
    sys.exit(bool(missed))


if __name__ == "__main__":
    main()
