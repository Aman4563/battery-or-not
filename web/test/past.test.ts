// What a controller may see of the steps that are over: all of them, none ahead, and nothing that it
// could use to change what is billed.

import assert from "node:assert/strict";
import { test } from "node:test";

import { Battery, HomeYear } from "../src/engine/home.ts";
import { naive } from "../src/engine/meter.ts";
import { simulate, steps_of, type Past, type View } from "../src/engine/sim.ts";

const HOURS = 72;
const row = (value: (hour: number) => number): number[] => Array.from({ length: HOURS }, (_, k) => value(k));
const home = HomeYear({
  id: "three days",
  start: naive(2026, 6, 1),
  minutes: 60,
  load: row((k) => 300 + 10 * k),
  sun: row((k) => (k % 24 > 7 && k % 24 < 17 ? 500 : 0)),
  cars: [{ arrive: 20, leave: 30, need_wh: 5000 }],
  grid: row(() => 1).map((_, k) => k !== 40),
  simulated: ["everything"],
});
const asked = (view: View) => ({ battery_wh: view.solar_wh ? 700 : -400, car_wh: 900 });

test("a controller sees every step that is over, as it was, and no other", () => {
  const seen: (Past | undefined)[][] = [];
  const run = simulate(home, Battery(5000, 2500), 3000, {
    decide(view) {
      const { past } = view;
      seen.push([past.at(0), past.at(-1), past.at(past.length), past.at(-past.length - 1)]);
      assert.equal(past.length, seen.length - 1);
      return asked(view);
    },
  });
  const steps = steps_of(run);
  assert.equal(steps.length, HOURS);
  assert.equal(steps.filter((step) => !step.grid).length, 1);
  assert.ok(steps.some((step) => step.car_wh) && steps.some((step) => step.exported_wh));
  seen.forEach(([first, last, next, before], index) => {
    assert.deepEqual(first, index ? steps[0] : undefined);
    assert.deepEqual(last, index ? steps[index - 1] : undefined);
    assert.deepEqual([next, before], [undefined, undefined]);
  });
});

test("a controller can't change what is billed", () => {
  const battery = Battery(5000, 2500);
  const honest = simulate(home, battery, 3000, { decide: asked });
  const other = simulate(home, battery, 3000, {
    decide(view) {
      const last = view.past.at(-1);
      if (last) Object.assign(last, { imported_wh: 0, exported_wh: 99_999, battery_wh: 0 });
      return asked(view);
    },
  });
  assert.deepEqual(steps_of(other), steps_of(honest));
});
