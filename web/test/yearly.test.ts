// Whole years of made-up homes: every cost and every unit equal to Python's, on every tariff, scheme
// and reading, and the same answer from them. It shows that both agree, not that they are right. The
// homes that were worked out by hand are for that, in `test_yearly.py`.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { answer } from "../src/engine/answer.ts";
import { HomeYear } from "../src/engine/home.ts";
import { range_of } from "../src/engine/offers.ts";
import { name_of, RUNS, yearly } from "../src/engine/yearly.ts";
import { load, ROOT, tariff_ids } from "./files.ts";
import { cases, differs, outcome, shown } from "./python.ts";

const FILE = JSON.parse(
  readFileSync(new URL("src/batteryornot/what_sellers_ask.json", ROOT), "utf8"),
);
const TARIFFS = new Map(tariff_ids().map((id) => [id, load(id)]));

function worked_out(one: any): unknown {
  return outcome(() => {
    const runs = one.runs.map((index: number) => RUNS[index]);
    const made = HomeYear(one.made);
    const results = yearly(one.home, one.battery, TARIFFS.get(one.tariff)!, made, runs);
    const said = answer(results, range_of(FILE), one.battery.capacity_wh, made.simulated);
    return {
      results: results.map((r) => ({ ...r, missing: r.missing.map((gap) => gap.item) })),
      answer: shown(said),
    };
  });
}

test("both languages work out the same year", { timeout: 900_000 }, async () => {
  const homes = new Map<string, number>();
  const readings = new Set<string>();
  const refused = new Set<string>();
  const runs = new Map<number, number>();
  let [cuts, contracts] = [0, 0];
  let line = 0;
  for await (const one of cases("yearly_cases.py")) {
    line += 1;
    if (one.kind === "runs") {
      const listed = RUNS.map((rule) => ({ rule: rule.fields(), name: name_of(rule) }));
      assert.equal(differs(listed, one.expect), null, "the lists of runs differ");
      continue;
    }
    const where = differs(worked_out(one), one.expect);
    assert.equal(where, null, `case ${line} (${one.tariff}, ${one.home.scheme}) differs at ${where}`);
    if ("refused" in one.expect) {
      refused.add(one.expect.refused);
      continue;
    }
    const key = `${one.tariff} ${one.home.scheme}`;
    homes.set(key, (homes.get(key) ?? 0) + 1);
    for (const index of one.runs) runs.set(index, (runs.get(index) ?? 0) + 1);
    for (const result of one.expect.results) readings.add(`${one.tariff} ${result.reading}`);
    if (one.expect.results[0].cuts) cuts += 1;
    if (one.expect.results[0].contract) contracts += 1;
  }
  assert.ok([...homes.values()].reduce((a, b) => a + b, 0) >= 200, "too few homes");
  assert.equal(homes.size, 9, "not every tariff and scheme");
  assert.ok([...homes.values()].every((n) => n >= 20));
  assert.equal(readings.size, 19, "not every reading");
  assert.equal(runs.size, RUNS.length, "not every run");
  assert.ok(refused.size >= 6, "too few refusals");
  assert.ok(cuts >= 20, "too few homes with power cuts");
  assert.ok(contracts >= 10, "too few homes on a bigger contract");
});
