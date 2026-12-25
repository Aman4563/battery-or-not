// The bills worked out by hand from the official text. Python runs the same files.

import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { test } from "node:test";

import { Bank, bill, Choices, Home } from "../src/engine/bill.ts";
import { day_bounds, Readings } from "../src/engine/meter.ts";
import { load, ROOT, tariff_ids } from "./files.ts";

const FOLDER = new URL("tests/fixtures/bills/", ROOT);

/** An amount in rupees as printed, in paise, without going through a fraction. */
export function paise(text: string): number {
  const found = /^(-?)(\d+)(?:\.(\d{1,2}))?$/.exec(text);
  assert.ok(found, `not an amount: ${text}`);
  const [, sign, whole, part = ""] = found;
  return (sign ? -1 : 1) * (Number(whole) * 100 + Number(part.padEnd(2, "0")));
}

const wh = (units: number): number => Math.round(units * 1000);

function split(bounds: readonly number[], units: Record<string, number>): number[] {
  const by_start = new Map(
    Object.entries(units).map(([at, v]) => [Number(at.slice(0, 2)) * 60 + Number(at.slice(3)), wh(v)]),
  );
  for (const start of by_start.keys()) assert.ok(bounds.slice(0, -1).includes(start));
  return bounds.slice(0, -1).map((start) => by_start.get(start) ?? 0);
}

let count = 0;
for (const name of readdirSync(FOLDER).filter((n) => n.endsWith(".json")).sort()) {
  const tariff_id = name.replace(/\.json$/, "");
  for (const one of JSON.parse(readFileSync(new URL(name, FOLDER), "utf8"))) {
    count += 1;
    test(`${tariff_id}: ${one.name}`, () => {
      const tariff = load(tariff_id);
      const bounds = day_bounds(tariff);
      const readings = Readings({
        month: `${one.month}-01`,
        bounds,
        imported: split(bounds, one.imported),
        exported: split(bounds, one.exported),
        peak_w: wh(one.peak_kw),
        generated: one.generated === undefined ? null : wh(one.generated),
      });
      const { contract_kw = 5, solar_kw = 0, ...given } = one.home;
      const home = Home({ ...given, contract_w: wh(contract_kw), solar_w: wh(solar_kw) });
      const result = bill(
        readings,
        home,
        tariff,
        Bank(one.bank_wh, paise(one.credit)),
        Choices(one.choices ?? {}),
      );
      const lines = result.lines.filter((l) => l.label !== "Credit moved to the next bill");
      assert.deepEqual(
        lines.map((l) => l.paise),
        one.lines.map(paise),
      );
      assert.equal(result.total, paise(one.total));
      assert.deepEqual(result.bank, Bank(one.bank_after_wh, paise(one.credit_after)));
      assert.ok(result.lines.every((l) => l.cite.length));
    });
  }
}

test("every tariff has hand-worked bills", () => {
  assert.ok(count >= 15 && tariff_ids().length === 3);
});
