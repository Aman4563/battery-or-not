// Answers that were worked out by hand. Every amount and offer here is invented to reach a case.

import assert from "node:assert/strict";
import { test } from "node:test";

import { answer, offer, Range, yearly_cost, type Option } from "../src/engine/answer.ts";
import type { Missing } from "../src/engine/tariff.ts";

// Rs 20,000 to 30,000 a kWh, 10 to 15 years, far more cycles than are used, no interest.
// For 5 kWh that is from 100,000 / 15 = 6,666.67 to 150,000 / 10 = 15,000 rupees a year.
const CAPACITY = 5000;
const SPAN = Range({
  price: [2_000_000, 3_000_000],
  years: [10, 15],
  cycles: [100_000, 100_000],
  interest: [0, 0],
});

/** Rs 2.00 a unit, and 50 paise of duty on that. */
const SURCHARGE: Missing = {
  item: "The fuel surcharge",
  plain: "the fuel surcharge",
  about: "other",
  could_change_answer: true,
  above_load_kw: null,
  highest: { rate: 20_000, duty: 5000, when: "once", cite: [] },
  only: null,
};

/** A battery that saves so many rupees as billed, and has so many units less on its bills. */
function ask(rupees: number, units = 0, span = SPAN) {
  const option = (saved: number, less: number): Option => ({
    cost: 3_000_000 - saved * 100,
    billed_wh: 5_000_000 - less * 1000,
    discharged_wh: 0,
  });
  const one = {
    reading: "one",
    without: { "do nothing": option(0, 0), "charge the car later": option(0, 0) },
    battery: [option(rupees, units)],
    missing: [SURCHARGE],
    scheme: null,
    disputed: false,
    rules: null,
    left_out: null,
  };
  return answer([one], span, CAPACITY);
}

const CAVEAT =
  " That leaves out installation and an inverter, and counts the whole stated size as usable.";

test("what a battery costs in a year", () => {
  // Rs 100,000 over 10 years.
  assert.equal(yearly_cost(2_000_000, CAPACITY, 10, 6000, 0), 1_000_000);
  // 600 full cycles a year use up 3,000 in 5 years.
  assert.equal(yearly_cost(2_000_000, CAPACITY, 10, 3000, 0, 3_000_000), 2_000_000);
  // At 10% interest: 100,000 x 0.1 / (1 - 1.1**-10) = 16,274.54 rupees.
  assert.equal(yearly_cost(2_000_000, CAPACITY, 10, 6000, 1000), 1_627_454);
  // A tenth of the price in paise. Half a paisa goes up.
  const costs = [0, 4, 5, 14, 15].map((price) => yearly_cost(price, 1000, 10, 6000, 0));
  assert.deepEqual(costs, [0, 0, 1, 1, 2]);
});

test("yes, no, and where it turns", () => {
  assert.equal(
    ask(15_001).sentence,
    "Yes. A 5 kWh battery can pay for itself here, at every price and lifetime we looked at." + CAVEAT,
  );
  assert.deepEqual([15_000, 6667, 6666].map((saved) => ask(saved).verdict), ["depends", "depends", "no"]);
  // Rs 9,000 a year for 10 years is Rs 18,000 for each kWh, and for 15 years Rs 27,000.
  const found = ask(9000);
  assert.deepEqual(found.turns, [
    { years: 10, shape: "never", rupees: null },
    { years: 15, shape: "below", rupees: 27_000 },
  ]);
  assert.equal(
    found.sentence,
    "It depends. A 5 kWh battery pays at none of the prices we looked at if it lasts 10 years, and " +
      "only below Rs 27,000 per kWh of its size if it lasts 15." +
      CAVEAT,
  );
});

test("the surcharge and its duty are charged on the units", () => {
  // Rs 6,000 and Rs 2.50 a unit: 266 units make it Rs 6,665, and 267 units Rs 6,667.50.
  assert.equal(ask(6000, 266).verdict, "no");
  assert.deepEqual(ask(6000, 267).depends_on, ["surcharge", "price", "years"]);
  // Rs 16,000 less Rs 2.50 a unit: 399 units more leave Rs 15,002.50, and 400 units Rs 15,000.
  assert.equal(ask(16_000, -399).verdict, "yes");
  assert.equal(
    ask(16_000, -400).sentence,
    "It depends on the fuel surcharge, which changes from month to month. Without it, a 5 kWh battery " +
      "can pay for itself here, at every price and lifetime we looked at. At Rs 2.00 a unit, the " +
      "highest that we found in an official text, it pays only below Rs 30,000 per kWh of its size if " +
      "it lasts 10 years, and can pay at every price we looked at if it lasts 15." +
      CAVEAT,
  );
});

test("one offer says how long it would have to last", () => {
  // Rs 125,000 over 10 years is Rs 12,500 a year. At Rs 12,000 a year it takes 10.4 years.
  assert.equal(
    ask(12_000, 0, offer(SPAN, 125_000, "5", 10)).sentence,
    "No. Over the 10 years of its warranty, this 5 kWh offer doesn't pay for itself here. It would " +
      "have to last 11 years.",
  );
});
