// Reads the cases of random_cases.py from standard input and says "equal" or "different at field".
// It never prints an amount.

import { readFileSync } from "node:fs";
import { createInterface } from "node:readline";

import { answer, Range } from "../web/src/engine/answer.ts";
import { Home } from "../web/src/engine/bill.ts";
import { Battery, HomeYear } from "../web/src/engine/home.ts";
import { naive } from "../web/src/engine/meter.ts";
import { parse_tariff } from "../web/src/engine/tariff.ts";
import { RUNS, yearly } from "../web/src/engine/yearly.ts";

const TARIFFS = new Map(
  ["bihar-ds2", "kerala-lt1", "maharashtra-lt1b"].map((id) => [
    id,
    parse_tariff(JSON.parse(readFileSync(new URL(`../src/batteryornot/tariffs/${id}.json`, import.meta.url), "utf8"))),
  ]),
);

function where(a: any, b: any, at = ""): string | null {
  if (a === b) return null;
  if (typeof a !== "object" || typeof b !== "object" || !a || !b) return at || "it";
  if (Array.isArray(a) !== Array.isArray(b)) return at;
  for (const k of new Set([...Object.keys(a), ...Object.keys(b)])) {
    const found = where(a[k], b[k], `${at}.${k}`);
    if (found) return found;
  }
  return null;
}

const tried = (work: () => any): any => {
  try {
    return work();
  } catch (error) {
    return { refused: (error as Error).message };
  }
};
const said = (found: any): any =>
  found.refused ? found : { ...found, margin: found.margin && [found.margin.top, found.margin.bottom] };

const count = { homes: 0, refused_homes: 0, answers: 0, different: 0, yes: 0, no: 0, depends: 0 };
const say = (line: number, at: string | null): void => {
  if (!at) return;
  count.different += 1;
  if (count.different <= 20) console.log(`case ${line}: different at ${at}`);
};

let line = 0;
for await (const text of createInterface({ input: process.stdin, crlfDelay: Infinity })) {
  const one = JSON.parse(text);
  line += 1;
  if (one.kind === "answer") {
    const found = said(tried(() => answer(one.results, Range(one.span), one.size)));
    count.answers += 1;
    if (found.verdict) count[found.verdict as "yes"] += 1;
    say(line, where(found, one.expect));
    continue;
  }
  count.homes += 1;
  const { capacity_wh, power_w, ...rest } = one.battery;
  const work = tried(() =>
    yearly(Home(one.home), Battery(capacity_wh, power_w, rest), TARIFFS.get(one.tariff)!,
      HomeYear({ ...one.made, start: naive(2026, 4, 1) }), one.runs.map((i: number) => RUNS[i]!)),
  );
  if (work.refused) {
    count.refused_homes += 1;
    say(line, where(work, one.expect));
    continue;
  }
  const plain = work.map((r: any) => ({ ...r, missing: r.missing.map((g: any) => g.item) }));
  say(line, where(plain, one.expect));
  for (const [span, expect] of one.answers) {
    const found = said(tried(() => answer(work, Range(span), capacity_wh, one.made.simulated)));
    count.answers += 1;
    if (found.verdict) count[found.verdict as "yes"] += 1;
    say(line, where(found, expect));
  }
}
console.log(count.different ? "DIFFERENT" : "equal", JSON.stringify(count));
