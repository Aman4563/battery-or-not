// Hand-worked cases for reading the meter, carrying a bank and settling it. Python runs the same
// files.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { Bank, Choices, settle, year } from "../src/engine/bill.ts";
import { days_in, naive, read_meter, type Step } from "../src/engine/meter.ts";
import { load, ROOT } from "./files.ts";
import { home_of, paise, reading } from "./cases.ts";

const cases = (name: string): any[] =>
  JSON.parse(readFileSync(new URL(`tests/fixtures/year/${name}.json`, ROOT), "utf8"));

for (const one of cases("year-end"))
  test(one.name, () => {
    const bank = Bank(one.bank_wh, paise(one.credit));
    const lines = settle(bank, home_of(one), load(one.tariff), Choices(one.choices ?? {}));
    assert.deepEqual(
      lines.map((l) => l.paise),
      one.lines.map(paise),
    );
    assert.ok(lines.every((l) => l.cite.length));
  });

for (const one of cases("two-months"))
  test(one.name, () => {
    const tariff = load(one.tariff);
    const months = one.months.map((m: any) =>
      reading(tariff, { ...m, month: m.month, peak_kw: 1 }),
    );
    const result = year(months, home_of(one), tariff);
    assert.deepEqual(
      result.bills.map((b) => b.total),
      one.bills.map(paise),
    );
    assert.deepEqual(
      result.bills.map((b) => b.bank.wh),
      one.banks_wh,
    );
    assert.deepEqual(
      result.settlements.map((l) => l.paise),
      one.settlements.map(paise),
    );
    assert.deepEqual([result.total, result.bank], [paise(one.total), Bank()]);
  });

/** Every step of the month, with nothing in it but what the case lists. */
function month_of_steps(one: any): Step[] {
  const year_number = Number(one.month.slice(0, 4));
  const month_number = Number(one.month.slice(5, 7));
  const first = naive(year_number, month_number, 1);
  const count = (days_in(year_number, month_number) * 24 * 60) / one.minutes;
  const listed = new Map<number, any>(
    one.steps.map((s: any) => {
      const [hour, minute] = s.at.split(":").map(Number);
      return [naive(year_number, month_number, s.day, hour, minute), s];
    }),
  );
  const steps = Array.from({ length: count }, (_, index) => {
    const start = first + one.minutes * index;
    const { imported = 0, exported = 0 } = listed.get(start) ?? {};
    listed.delete(start);
    return { start, minutes: one.minutes, imported, exported, generated: null };
  });
  assert.equal(listed.size, 0);
  return steps;
}

const clock = (at: number): string =>
  `${String(Math.floor(at / 60)).padStart(2, "0")}:${String(at % 60).padStart(2, "0")}`;

for (const one of cases("meter"))
  test(one.name, () => {
    const found = read_meter(month_of_steps(one), load(one.tariff));
    for (const name of ["imported", "exported"] as const) {
      const by_start = found[name].map((a, i) => [clock(found.bounds[i]!), a] as const);
      assert.deepEqual(Object.fromEntries(by_start.filter(([, a]) => a)), one[name]);
    }
    assert.equal(found.peak_w, one.peak_w);
  });
