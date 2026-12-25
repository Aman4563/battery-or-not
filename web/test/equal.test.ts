// The same answers in both languages, to the paisa and the watt-hour, on random made-up cases.
//
// This shows that the two engines agree. It does not show that a bill is right: both can share one
// mistake. The hand-worked bills are for that.
//
// Python pipes the cases here. Nothing is stored, and a failure names the case and the field, never
// an amount.

import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { createInterface } from "node:readline";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

import { bill, settle, ways, type Home } from "../src/engine/bill.ts";
import { HomeYear } from "../src/engine/home.ts";
import { read_meter } from "../src/engine/meter.ts";
import { Rule, tune } from "../src/engine/rules.ts";
import {
  discharged_wh,
  score,
  simulate,
  steps_of,
  type Action,
  type Run,
} from "../src/engine/sim.ts";
import { load, ROOT } from "./files.ts";

/** Where two values first differ, or null. It says where, never what. */
function differs(ours: unknown, theirs: unknown, at = ""): string | null {
  if (ours === theirs) return null;
  if (typeof ours !== "object" || typeof theirs !== "object" || !ours || !theirs) return at || "it";
  const names = new Set([...Object.keys(ours), ...Object.keys(theirs)]);
  if (Array.isArray(ours) !== Array.isArray(theirs)) return at || "it";
  for (const name of names) {
    const found = differs((ours as any)[name], (theirs as any)[name], `${at}.${name}`);
    if (found) return found;
  }
  return null;
}

function outcome(work: () => unknown): unknown {
  try {
    return work();
  } catch (error) {
    if (error instanceof RangeError) throw error;
    return { refused: (error as Error).message };
  }
}

function billed(one: any, home: Home): unknown {
  const tariff = load_once(one.tariff);
  const made = bill(one.readings, home, tariff, one.bank, one.choices);
  const missing = made.missing.map((g) => ({
    item: g.item,
    about: g.about,
    could_change_answer: g.could_change_answer,
    above_load_kw: g.above_load_kw,
    only: g.only,
    plain: g.plain,
    highest: g.highest,
  }));
  return { bill: { ...made, missing }, settled: settle(made.bank, home, tariff, one.choices) };
}

const tariffs = new Map<string, ReturnType<typeof load>>();
function load_once(id: string): ReturnType<typeof load> {
  if (!tariffs.has(id)) tariffs.set(id, load(id));
  return tariffs.get(id)!;
}

const scored = (run: Run, one: any): unknown => {
  const found = score(run, one.home, load_once(one.tariff), one.wear, one.choices);
  return {
    bills: found.bill.bills.map((b) => b.total),
    settlements: found.bill.settlements.map((l) => l.paise),
    banks: found.bill.bills.map((b) => b.bank),
    wear: found.wear_paise,
    missed_car: found.missed_car_paise,
    total: found.total,
  };
};

function controller(one: any) {
  if (one.rule) return Rule(one.rule);
  let at = 0;
  return { decide: (): Action => one.asked[at++] };
}

const WORK: Record<string, (one: any) => unknown> = {
  ways: (one) => {
    const month = one.readings.month;
    return outcome(() => ways(one.home, load_once(one.tariff), month));
  },
  month: (one) => outcome(() => billed(one, one.home)),
  meter: (one) => outcome(() => read_meter(one.steps, load_once(one.tariff))),
  run: (one) => {
    const run = simulate(
      HomeYear(one.made),
      one.battery,
      one.solar_w,
      controller(one),
      one.start,
    );
    if (one.rule) assert.equal(Rule(one.rule).settings, one.settings);
    return {
      steps: steps_of(run),
      stored: run.stored,
      unserved: run.unserved,
      wasted: run.wasted,
      corrections: run.corrections,
      missed_car_wh: run.missed_car_wh,
      discharged_wh: discharged_wh(run),
      score: outcome(() => scored(run, one)),
    };
  },
  tune: (one) => {
    const tariff = load_once(one.tariff);
    const training = one.training.map(HomeYear);
    const best = tune(training, (rule, made) => {
      const battery = rule.battery ? one.battery : { ...one.battery, capacity_wh: 0, power_w: 0 };
      const run = simulate(made, battery, one.home.solar_w, rule);
      return score(run, one.home, tariff, one.wear).total;
    });
    return [...best.values()].map((rule) => ({ rule: rule.fields(), settings: rule.settings }));
  },
};

test("both engines say the same about every case", { timeout: 600_000 }, async () => {
  const python = spawn("uv", ["run", "--locked", "python", "scripts/engine_cases.py"], {
    cwd: fileURLToPath(ROOT),
    stdio: ["ignore", "pipe", "inherit"],
  });
  const ended = new Promise<number | null>((done) => python.on("close", done));
  const seen: Record<string, number> = {};
  const readings = new Map<string, number>();
  const rules = new Map<string, number>();
  let line = 0;
  let longer = 0;
  for await (const text of createInterface({ input: python.stdout, crlfDelay: Infinity })) {
    const one = JSON.parse(text);
    line += 1;
    const where = differs(WORK[one.kind]!(one), one.expect);
    if (where) {
      python.kill();
      assert.fail(`case ${line} (${one.kind}, ${one.tariff}) differs at ${where}`);
    }
    seen[one.kind] = (seen[one.kind] ?? 0) + 1;
    if (one.kind === "month" && !("refused" in one.expect)) {
      const key = [one.tariff, one.home.scheme, ...Object.values(one.choices)].join(" ");
      readings.set(key, (readings.get(key) ?? 0) + 1);
    }
    if (one.kind === "run") {
      assert.ok(!("refused" in one.expect.score), `case ${line} has no bill to compare`);
      if (one.expect.score.bills.length > 1) longer += 1;
      const name = one.rule?.name ?? "asked";
      rules.set(name, (rules.get(name) ?? 0) + one.made.load.length / (1440 / one.made.minutes));
    }
  }
  assert.equal(await ended, 0, "the cases did not all arrive");
  const priced = [...readings.values()].reduce((a, b) => a + b, 0);
  assert.ok(priced >= 10_000, "too few months");
  assert.equal(readings.size, 19, "not every tariff, scheme and reading");
  assert.ok([...readings.values()].every((n) => n >= 100));
  assert.equal(rules.size, 9, "not every rule");
  assert.ok([...rules.values()].every((days) => days >= 200), "too few days");
  assert.ok(longer >= 27, "too few runs over more than one month");
  assert.ok(seen.meter! >= 300 && seen.tune === 1);
});
