// Answers that were worked out by hand. Every amount and offer here is invented to reach a case.

import assert from "node:assert/strict";
import { test } from "node:test";

import {
  answer,
  offer,
  Range,
  yearly_cost,
  type Contract,
  type Option,
  type Results,
} from "../src/engine/answer.ts";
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

const TAX: Missing = { ...SURCHARGE, item: "A tax", plain: "a tax", highest: null };

/** A battery that saves so many rupees as billed, and has so many units less on its bills. */
function results(rupees: number, units = 0): Results {
  const option = (saved: number, less: number): Option => ({
    cost: 3_000_000 - saved * 100,
    billed_wh: 5_000_000 - less * 1000,
    discharged_wh: 0,
  });
  return {
    reading: "one",
    without: { "do nothing": option(0, 0), "charge the car later": option(0, 0) },
    battery: [option(rupees, units)],
    missing: [SURCHARGE],
    scheme: null,
    disputed: false,
    rules: null,
    left_out: null,
    cuts: false,
    contract: null,
  };
}

const ask = (rupees: number, units = 0, span = SPAN, more: Partial<Results> = {}) =>
  answer([{ ...results(rupees, units), ...more }], span, CAPACITY);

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
    { years: 10, shape: "never", rupees: null, whole_rupees: null },
    { years: 15, shape: "below", rupees: 27_000, whole_rupees: 135_000 },
  ]);
  assert.equal(
    found.sentence,
    "It depends. A 5 kWh battery pays at none of the prices we looked at if it lasts 10 years, and " +
      "only below Rs 1,35,000 (Rs 27,000 per kWh of its size) if it lasts 15." +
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
      "highest that we found in an official text, it pays only below Rs 1,50,000 (Rs 30,000 per kWh " +
      "of its size) if it lasts 10 years, and can pay at every price we looked at if it lasts 15." +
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

test("what counts on the surcharge names it", () => {
  // Rs 9,000 a year as billed, and Rs 10,000 with Rs 2.50 on each of 400 units. Over 15 years that is
  // Rs 27,000 for each kWh, or the whole Rs 30,000.
  const turns = ask(9000, 400);
  assert.deepEqual(turns.depends_on, ["surcharge", "price", "years"]);
  assert.equal(
    turns.sentence,
    "It depends on the fuel surcharge, which changes from month to month. Without it, a 5 kWh battery " +
      "pays at none of the prices we looked at if it lasts 10 years, and only below Rs 1,35,000 (Rs " +
      "27,000 per kWh of its size) if it lasts 15. At Rs 2.00 a unit, the highest that we found in an " +
      "official text, it pays at none of the prices we looked at if it lasts 10 years, and only below " +
      "Rs 1,50,000 (Rs 30,000 per kWh of its size) if it lasts 15." +
      CAVEAT,
  );
  // An offer of Rs 125,000 that saves Rs 8,000 a year lasts 16 years before it pays: 15.6 of them. At
  // Rs 9,000 it would be 14. No bill here has the surcharge, so 16 is what holds.
  assert.equal(
    ask(8000, 400, offer(SPAN, 125_000, "5", 10)).sentence,
    "No. Over the 10 years of its warranty, this 5 kWh offer doesn't pay for itself here. It would " +
      "have to last 16 years.",
  );
});

test("a near answer says how near it is as billed", () => {
  // The least that it costs is Rs 6,666.67 a year: 1.33 times Rs 5,000, and 3.33 times Rs 2,000.
  const missing = [TAX, SURCHARGE];
  const billed = ask(5000, 0, SPAN, { missing });
  assert.deepEqual(billed.depends_on, ["missing"]);
  assert.equal(
    billed.sentence,
    "It depends on what isn't in this bill: a tax. As billed here, a 5 kWh battery doesn't pay, but " +
      "it would only have to save more than 1.3 times as much.",
  );
  // Rs 2.50 on each of 1,200 units makes Rs 5,000 of Rs 2,000.
  const lifted = ask(2000, 1200, SPAN, { missing });
  assert.deepEqual(lifted.depends_on, ["surcharge", "missing"]);
  assert.deepEqual(lifted.named, ["a tax", "the fuel surcharge"]);
  assert.equal(
    lifted.sentence,
    "It depends on what isn't in this bill: a tax and the fuel surcharge. As billed here, a 5 kWh " +
      "battery doesn't pay, and it would have to save more than 3.3 times as much. At a fuel " +
      "surcharge of Rs 2.00 a unit, the highest that we found in an official text, it doesn't pay, " +
      "but it would only have to save more than 1.3 times as much.",
  );
});

test("a battery that can pay comes with what a home can't know", () => {
  assert.equal(ask(6000).hindsight, null);
  for (const rupees of [9000, 16_000])
    assert.equal(
      ask(rupees).hindsight,
      "This is for the way to run the battery that turned out cheapest, picked once the year was " +
        "over. A battery in your home can't do that, so it can save less.",
    );
});

test("power cuts and a contract that fits have sentences of their own", () => {
  const no =
    "No. A 5 kWh battery doesn't pay for itself here, even at the lowest price and longest life we " +
    "looked at.";
  assert.equal(
    ask(6000, 0, SPAN, { cuts: true }).sentence,
    `${no} A battery can also carry you through power cuts while its charge lasts. We count what ` +
      "that energy costs, and put no price on having light.",
  );
  const contract: Contract = {
    own_w: 2000,
    taken_w: 4000,
    peak_w: 3401,
    before: 13_312_000,
    after: 13_120_000,
    car_moved: false,
  };
  const words = (car: string): string =>
    `${no} Your contract is for 2 kW and you use up to 3.5${car}. One for 4 kW ends the double ` +
    "charge and saves Rs 1,920 a year: without a battery you would pay Rs 1,31,200 and not Rs " +
    "1,33,120. We compared the battery on that contract.";
  assert.equal(ask(6000, 0, SPAN, { contract }).sentence, words(""));
  assert.equal(
    ask(6000, 0, SPAN, { contract: { ...contract, car_moved: true } }).sentence,
    words(", even if the car is charged at another time"),
  );
});
