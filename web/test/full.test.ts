// A full battery buys nothing more, as in `test_sim.py`. Until 26 December 2026 it stayed one
// watt-hour short, and bought another in every step.

import assert from "node:assert/strict";
import { test } from "node:test";

import { Battery, HomeYear } from "../src/engine/home.ts";
import { Rule } from "../src/engine/rules.ts";
import { simulate } from "../src/engine/sim.ts";

const BATTERIES = [
  Battery(5000, 2500),
  Battery(6080, 3200),
  Battery(3001, 1500, { into: 901 }),
  Battery(999, 5000, { into: 873 }),
  Battery(13_501, 700, { into: 1000 }),
];

/** Thirty days in which every step uses and makes the same. */
function flat(minutes: number, load_wh: number, sun_wh: number): HomeYear {
  const steps = Array.from({ length: (30 * 24 * 60) / minutes }, (_, i) => i);
  return HomeYear({
    id: "flat",
    start: Date.UTC(2026, 5, 1) / 60_000,
    minutes,
    load: steps.map(() => load_wh),
    sun: steps.map(() => sun_wh),
    cars: [],
    grid: steps.map(() => true),
    simulated: ["everything"],
  });
}

for (const minutes of [60, 30, 15]) {
  test(`a full battery buys nothing more, in steps of ${minutes} minutes`, () => {
    for (const battery of BATTERIES) {
      for (const percent of [100, 75, 50, 25]) {
        const rule = Rule({
          name: "fills",
          battery: true,
          give: [0, 0],
          fill: [0, 1440],
          fill_to_percent: percent,
        });
        const { amounts, stored } = simulate(flat(minutes, 400, 0), battery, 0, rule);
        const reached = stored.indexOf(Math.floor((battery.capacity_wh * percent) / 100));
        assert.ok(reached > 0, `${battery.capacity_wh} Wh never gets to ${percent}%`);
        assert.ok(amounts.battery.slice(0, reached).every((moved) => moved > 0));
        assert.ok(amounts.battery.slice(reached).every((moved) => moved === 0));
        assert.ok(amounts.imported.slice(reached).every((taken) => taken === 400));
      }
    }
  });

  test(`spare sun fills a battery to the last watt-hour, in steps of ${minutes} minutes`, () => {
    for (const battery of BATTERIES.slice(0, 3)) {
      const rule = Rule({ name: "sun", battery: true });
      const { amounts, stored } = simulate(flat(minutes, 100, 300), battery, 1000, rule);
      const reached = stored.indexOf(battery.capacity_wh);
      assert.ok(reached > 0, `${battery.capacity_wh} Wh never gets full`);
      assert.ok(amounts.exported.slice(reached).every((sent) => sent === 200));
    }
  });
}
