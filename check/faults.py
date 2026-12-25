"""Plant one fault at a time in a copy and say which tests notice it. No amount is printed."""

import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TS, PY = "web/src/engine/", "src/batteryornot/"
WEB = [
    ("none planted", TS + "answer.ts", "// Words.", "// Words. "),
    ("a tie pays", TS + "answer.ts", "return cost < run.paise || (cost === 0 && run.paise === 0);", "return cost <= run.paise;"),
    ("every price said where it holds at neither end", TS + "answer.ts", 'if (reached > high) return { years, shape: "every", rupees: null };', 'if (price > high) return { years, shape: "every", rupees: null };'),
    ("how close a yes is as billed, taken at the worse end", TS + "answer.ts", 'const here = figures === "yes" ? spare(ends[0]!, span, capacity_wh) : null;', "const here = null as Margin | null;"),
    ("only the run that saves most is kept", TS + "answer.ts", "if (!kept.length || run.discharged_wh < kept.at(-1)!.discharged_wh) kept.push(run);", "if (!kept.length) kept.push(run);"),
    ("April's units carry no surcharge", TS + "yearly.ts", "sum(bills.map((bill) => bill.billed_wh))", "sum(bills.slice(1).map((bill) => bill.billed_wh))"),
    ("a part fill fills the battery", TS + "rules.ts", "floor_of(view.capacity_wh, rule.fill_to_percent, 100)", "floor_of(view.capacity_wh, 100, 100)"),
    ("marketplace listings count for years and cycles", TS + "offers.ts", "found.offers.filter((offer) => !offer.marketplace)", "found.offers.filter(() => true)"),
    ("interest by a power, not by the series", TS + "answer.ts", "return 1 / ((1 + 1 / gain) * (rate / BASIS_POINTS));", "return (1 - (1 + rate / BASIS_POINTS) ** -years) / (rate / BASIS_POINTS);"),
    ("moving the car counted at the better end", TS + "answer.ts", "Math.min(...surcharges.map((rate) => cost_at(nothing, rate) - cost_at(option, rate)))", "Math.max(...surcharges.map((rate) => cost_at(nothing, rate) - cost_at(option, rate)))"),
    ("the part held back stays locked in a cut", TS + "sim.ts", "give = discharge_most(battery, have, power, false);", "give = discharge_most(battery, have, power);"),
]
PYTHON = [
    ("none planted", PY + "yearly.py", '"""The evening and the night cost the same there, so', '"""The evening and the night cost the same there; so'),
    ("no surcharge on the options without a battery", PY + "answer.py", "without = [[_cost(option, rate) for rate in surcharges] for option in one.without.values()]", "without = [[option.cost for rate in surcharges] for option in one.without.values()]"),
    ("a turn in between the ends is not seen", PY + "answer.py", 'turned = figures == "depends" and (len(set(at_ends)) > 1 or "depends" not in at_ends)', 'turned = figures == "depends" and len(set(at_ends)) > 1'),
    ("the evening of Kerala's 2025 rules ends at 22:00", PY + "yearly.py", "KERALA_SOLAR = Hours(MIDNIGHT, (18 * 60, 24 * 60)", "KERALA_SOLAR = Hours(MIDNIGHT, (18 * 60, 22 * 60)"),
    ("every reading gets the first one's bills", PY + "yearly.py", "bills = year(one.months, way, tariff, choices)", "bills = year(one.months, readings[0][0], tariff, readings[0][1])"),
    ("cycles run out twice as fast", PY + "answer.py", "min(years, cycles * capacity_wh / discharged_wh)", "min(years, cycles * capacity_wh / (2 * discharged_wh))"),
    ("Maharashtra's surcharge of another group of customers", PY + "tariffs/maharashtra-lt1b.json", '"rate": "2.35"', '"rate": "2.55"'),
    ("Bihar's unclear rule is called a dispute", PY + "yearly.py", 'scheme.status.state == "disputed"', 'scheme.status.state != "in_force"'),
    ("the prices of the kind reading said for the least kind", PY + "answer.py", "other = _turns(kind, ends, span, capacity_wh, min)", "other = _turns(kind, ends, span, capacity_wh, max)"),
    ("energy given in a cut wears nothing", PY + "sim.py", "return sum(-min(step.battery_wh, 0) for step in self.steps)", "return sum(-min(step.battery_wh, 0) for step in self.steps if step.grid)"),
    ("a home with cuts is billed as if there were none", PY + "yearly.py", "run = simulate(home_year, battery if rule.battery else NO_BATTERY, home.solar_w, rule)", "run = simulate(replace(home_year, grid=(True,) * len(home_year.grid)), battery if rule.battery else NO_BATTERY, home.solar_w, rule)"),
]
FILES = ["yearly", "answer", "offers", "public_text", "tariff", "year_cases", "sim"]


def planted(fault, folder):
    name, file, old, new = fault
    for part in ("src", "scripts", "tests", "docs", "web", "pyproject.toml", "uv.lock", "README.md", "LICENSE", ".python-version"):
        source = ROOT / part
        if source.is_dir():
            shutil.copytree(source, folder / part, symlinks=True, dirs_exist_ok=True)
        else:
            shutil.copy(source, folder / part)
    path = folder / file
    text = path.read_text("utf-8")
    if text.count(old) != 1:
        raise SystemExit(f"{name}: the place was found {text.count(old)} times")
    path.write_text(text.replace(old, new), "utf-8")


def web(fault):
    with tempfile.TemporaryDirectory() as at:
        folder = Path(at)
        planted(fault, folder)
        types = subprocess.run(["npx", "tsc", "--noEmit"], cwd=folder / "web", capture_output=True, text=True)
        out = subprocess.run("node --test --test-reporter=tap test/*.test.ts", shell=True, cwd=folder / "web", capture_output=True, text=True).stdout
        failed = sorted({m[1].strip() for m in re.finditer(r"^\s*not ok \d+ - (.*)$", out, re.M)})
        total = len(re.findall(r"^\s*(?:not )?ok \d+ - ", out, re.M))
        return f"[TypeScript] {fault[0]}: types {'fine' if types.returncode == 0 else 'WRONG'}, {total} tests, noticed by {failed or 'NOBODY'}"


def python(fault):
    with tempfile.TemporaryDirectory() as at:
        folder = Path(at)
        planted(fault, folder)
        subprocess.run(["uv", "sync", "--locked", "--quiet"], cwd=folder, check=True)
        files = [f"tests/unit/test_{name}.py" for name in FILES]
        subprocess.run(["uv", "run", "--locked", "pytest", "-q", "-m", "not slow", "--junitxml", "out.xml", *files], cwd=folder, capture_output=True)
        cases = list(ET.parse(folder / "out.xml").getroot().iter("testcase"))
        failed = sorted({f"{c.get('classname').rsplit('.', 1)[-1]}.{c.get('name').split('[')[0]}" for c in cases if c.find("failure") is not None or c.find("error") is not None})
        return f"[Python] {fault[0]}: {len(cases)} tests, noticed by {failed or 'NOBODY'}"


if __name__ == "__main__":
    kind, first, step, at_once = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4])
    chosen = (WEB if kind == "web" else PYTHON)[first::step]
    with ThreadPoolExecutor(at_once) as pool:
        for line in pool.map(web if kind == "web" else python, chosen):
            print(line, flush=True)
