// Amounts far past what a home uses. A product of two of them passes 2^53, where a JavaScript
// number stops being exact.

import assert from "node:assert/strict";
import { test } from "node:test";

import { bill, Home } from "../src/engine/bill.ts";
import { day_bounds, days_in, naive, read_meter, Readings } from "../src/engine/meter.ts";
import { load } from "./files.ts";

const kerala = load("kerala-lt1");
const home = Home({ phase: "single_phase", contract_w: 5000 });

const month = (at_six: number, each_other: number): Readings => {
  const bounds = day_bounds(kerala);
  const imported = bounds.slice(1).map((_, i) => (i === 1 ? at_six : each_other));
  const exported = bounds.slice(1).map(() => 0);
  return Readings({ month: "2026-06-01", bounds, imported, exported, peak_w: 1000 });
};

test("a bill for 10^15 + 13 Wh is exact to the paisa", () => {
  // 9.20 a unit: (10^15 + 13) Wh x 92,000 / 100,000 = 920,000,000,000,011.96 paise. Duty is 10% of
  // that: 92,000,000,000,001.2. The fixed charge is Rs 310 and the meter rent Rs 6.
  const made = bill(month(1_000_000_000_000_013, 0), home, kerala);
  assert.deepEqual(
    made.lines.map((l) => l.paise),
    [920_000_000_000_012, 31_000, 600, 92_000_000_000_001],
  );
  assert.equal(made.total, 1_012_000_000_031_613);
});

test("a total that can't be held exactly is refused", () => {
  assert.throws(() => bill(month(2_000_000_000_000_000, 2_000_000_000_000_000), home, kerala), {
    name: "RangeError",
  });
});

test("a very large step is split between two prices exactly", () => {
  const start = naive(2026, 6, 1);
  const steps = Array.from({ length: days_in(2026, 6) * 24 }, (_, i) => ({
    start: start + 60 * i,
    minutes: 60,
    // The hour from 23:00 is cut in half at 23:30.
    imported: i === 23 ? 1_000_000_000_000_001 : 0,
    exported: 0,
    generated: null,
  }));
  const found = read_meter(steps, kerala);
  assert.deepEqual(found.imported.slice(-2), [500_000_000_000_000, 500_000_000_000_001]);
  assert.equal(found.peak_w, 1_000_000_000_000_001);
});
