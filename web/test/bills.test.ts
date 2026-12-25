// The bills worked out by hand from the official text. Python runs the same files.

import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { test } from "node:test";

import { Bank, bill, Choices } from "../src/engine/bill.ts";
import { home_of, paise, reading } from "./cases.ts";
import { load, ROOT, tariff_ids } from "./files.ts";

const FOLDER = new URL("tests/fixtures/bills/", ROOT);

let count = 0;
for (const name of readdirSync(FOLDER).filter((n) => n.endsWith(".json")).sort()) {
  const tariff_id = name.replace(/\.json$/, "");
  for (const one of JSON.parse(readFileSync(new URL(name, FOLDER), "utf8"))) {
    count += 1;
    test(`${tariff_id}: ${one.name}`, () => {
      const tariff = load(tariff_id);
      const result = bill(
        reading(tariff, one),
        home_of(one),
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
