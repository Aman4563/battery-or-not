import assert from "node:assert/strict";
import { test } from "node:test";

import { ceil, ceil_of, check, floor_div, floor_of, rounded, rounded_of } from "../src/engine/num.ts";

const MOST = Number.MAX_SAFE_INTEGER;

test("division goes down, as in Python, for both signs", () => {
  assert.deepEqual([floor_div(7, 2), floor_div(-7, 2), floor_div(7, -2)], [3, -4, -4]);
  assert.deepEqual([ceil(7, 2), ceil(-7, 2), ceil(8, 2)], [4, -3, 4]);
  assert.equal(floor_div(MOST, 3), 3_002_399_751_580_330);
});

test("a quotient that ends close to a whole number is still cut and rounded exactly", () => {
  // Pairs whose product comes near each limit in the code, and one more or less.
  let seed = 7;
  const next = (below: number): number => (seed = (seed * 48_271) % 2_147_483_647) % below;
  for (let i = 0; i < 20_000; i += 1) {
    const bottom = 1 + next(i % 2 ? 1000 : 60_000_000);
    const limit = 2 ** (40 + (i % 13));
    const whole = Math.floor(limit / bottom) - next(3);
    for (const more of [-1, 0, 1]) {
      const top = (whole * bottom + more) * (i % 3 ? 1 : -1);
      const exact = (BigInt(top) - ((BigInt(top) % BigInt(bottom)) + BigInt(bottom)) % BigInt(bottom)) / BigInt(bottom);
      assert.equal(BigInt(floor_div(top, bottom)), exact);
      const half = BigInt(2 * Math.abs(top) + bottom) / BigInt(2 * bottom);
      assert.equal(BigInt(rounded_of(top, 1, bottom)), top < 0 ? -half : half);
    }
  }
});

test("rounding is half away from zero", () => {
  assert.deepEqual(
    [4, 5, 14, 15, -5, -4].map((n) => rounded(n, 10)),
    [0, 1, 1, 2, -1, 0],
  );
});

test("a product above 2^53 stays exact", () => {
  // 90,071,992,547,409.93 times 100,000 does not fit a number. Its last digits decide the rounding.
  assert.equal(rounded_of(9_007_199_254_740_991, 100_000, 200_000), 4_503_599_627_370_496);
  assert.equal(floor_of(MOST, 999, 1000), 8_998_192_055_486_250);
  assert.equal(ceil_of(MOST, 100_000, 100_000), MOST);
  assert.equal(rounded_of(MOST, -3, 3), -MOST);
  assert.equal(rounded_of(3_000_000_001, 3_000_000_001, 100_000), 90_000_000_060_000);
});

test("an amount that can't be held exactly is refused", () => {
  assert.throws(() => check(MOST + 1), RangeError);
  assert.throws(() => check(0.5), RangeError);
  assert.throws(() => rounded_of(MOST, 2, 1), RangeError);
  assert.throws(() => floor_of(MOST + 1, 1, 1), RangeError);
  assert.throws(() => rounded(MOST + 1, 1), RangeError);
});
