// The same answer in both languages on random made-up inputs: verdict, reasons, turning prices and
// the sentence to the letter. It shows that they agree, not that an answer is right. The cases that
// were worked out by hand are for that, in `answer.test.ts` and in Python.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { answer, offer, Range, yearly_cost } from "../src/engine/answer.ts";
import { range_of, read_offers } from "../src/engine/offers.ts";
import { ROOT } from "./files.ts";
import { cases, differs, outcome, shown } from "./python.ts";

const FILE = JSON.parse(
  readFileSync(new URL("src/batteryornot/what_sellers_ask.json", ROOT), "utf8"),
);

const WORK: Record<string, (one: any) => unknown> = {
  answer: (one) =>
    outcome(() => shown(answer(one.results, Range(one.span), one.capacity_wh, one.simulated))),
  costs: (one) =>
    one.asked.map((row: Parameters<typeof yearly_cost>) => yearly_cost(...row)),
  offer: (one) => {
    const [rupees, kwh, years, cycles] = one.asked;
    return outcome(() => offer(range_of(FILE), rupees, kwh, years, cycles));
  },
  file: (one) => {
    try {
      return range_of(read_offers(one.given ?? FILE));
    } catch {
      return null;
    }
  },
};

test("both languages give the same answer to the letter", { timeout: 600_000 }, async () => {
  const seen: Record<string, number> = {};
  const count = (name: string): number => (seen[name] = (seen[name] ?? 0) + 1);
  let line = 0;
  for await (const one of cases("answer_cases.py")) {
    line += 1;
    const where = differs(WORK[one.kind]!(one), one.expect);
    assert.equal(where, null, `case ${line} (${one.kind}) differs at ${where}`);
    count(one.kind);
    if (one.kind !== "answer") continue;
    if ("refused" in one.expect) {
      count("refused");
      continue;
    }
    count(one.expect.verdict);
    for (const name of one.expect.depends_on) count(`on ${name}`);
    for (const turn of one.expect.turns) count(turn.shape);
    if (one.span.own) count("own");
    if (one.results[0].cuts) count("cuts");
    if (one.results[0].contract) count("contract");
    if (one.expect.figures !== "depends" && one.expect.depends_on.includes("surcharge"))
      count("near by the surcharge");
    if (/In between it may not/.test(one.expect.sentence)) count("fails in between");
    else if (/In between it may/.test(one.expect.sentence)) count("pays in between");
  }
  assert.equal(seen["answer"], 5000);
  for (const name of ["yes", "no", "depends"]) assert.ok(seen[name]! >= 500, `too few ${name}`);
  for (const name of ["surcharge", "price", "years", "cycles", "interest", "reading"])
    assert.ok(seen[`on ${name}`]! >= 200, `too few on ${name}`);
  for (const name of ["on dispute", "on missing", "never", "below", "every", "own", "refused"])
    assert.ok(seen[name]! >= 50, `too few ${name}`);
  for (const name of ["cuts", "contract"]) assert.ok(seen[name]! >= 500, `too few with ${name}`);
  for (const name of ["fails in between", "pays in between", "near by the surcharge"])
    assert.ok(seen[name]! >= 5, `too few ${name}`);
});
