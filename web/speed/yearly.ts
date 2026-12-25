// How long an answer takes in a worker: one home and one tariff, every reading, every run of the
// list for a whole year, and the sentence. The homes are made up, and only times are printed.
//
// Run it with `node speed/yearly.ts`. Each home gets a new worker, so the first time includes the
// start of the engine, as it would on a page.

import { readFileSync } from "node:fs";
import { cpus } from "node:os";
import { isMainThread, parentPort, Worker, workerData } from "node:worker_threads";

import { answer } from "../src/engine/answer.ts";
import { Home } from "../src/engine/bill.ts";
import { Battery, HomeYear, type Session } from "../src/engine/home.ts";
import { naive } from "../src/engine/meter.ts";
import { range_of } from "../src/engine/offers.ts";
import { yearly } from "../src/engine/yearly.ts";
import { load, ROOT, tariff_ids } from "../test/files.ts";

const DAYS = 365;

/** A year without a pattern, with sun by day and a car on every second evening. */
function made_up(minutes: number): HomeYear {
  const per_hour = 60 / minutes;
  const hours = Array.from({ length: DAYS * 24 }, (_, k) => k);
  const row = hours.map((k) => (k * k * 31 + k * 104_729 + 7919) % 997);
  const each = (value: (hour: number) => number): number[] =>
    hours.flatMap((k) => Array<number>(per_hour).fill(Math.floor(value(k) / per_hour)));
  const cars = hours.slice(0, DAYS - 2).flatMap((day): Session[] => {
    if (day % 2) return [];
    const at = (hour: number): number => (day * 24 + hour) * per_hour;
    return [{ arrive: at(18), leave: at(31), need_wh: 2000 + row[day]! * 9 }];
  });
  return HomeYear({
    id: "made up",
    start: naive(2026, 4, 1),
    minutes,
    load: each((k) => 100 + row[k]!),
    sun: each((k) => (k % 24 >= 7 && k % 24 < 17 ? Math.floor((row[k]! * 700) / 997) : 0)),
    cars,
    grid: hours.flatMap(() => Array<boolean>(per_hour).fill(true)),
    simulated: ["everything"],
  });
}

if (isMainThread) {
  console.log(cpus()[0]?.model, process.version);
  console.log("ms the first time and again, for steps of 60 and of 30 minutes");
  for (const id of tariff_ids())
    for (const scheme of [null, ...load(id).solar.map((s) => s.id)]) {
      const times: string[] = [];
      for (const minutes of [60, 30]) {
        const worker = new Worker(new URL(import.meta.url), { workerData: { id, scheme, minutes } });
        const [first, again]: number[] = await new Promise((done, failed) => {
          worker.once("message", done);
          worker.once("error", failed);
        });
        times.push(`${Math.round(first!)} ${Math.round(again!)}`);
        await worker.terminate();
      }
      console.log(id, scheme ?? "no solar", "|", times.join(" | "));
    }
} else {
  const { id, scheme, minutes } = workerData;
  const file = new URL("src/batteryornot/what_sellers_ask.json", ROOT);
  const range = range_of(JSON.parse(readFileSync(file, "utf8")));
  const tariff = load(id);
  const solar_w = scheme ? 3000 : 0;
  const home = Home({ phase: "three_phase", contract_w: 5000, solar_w, scheme, on_time_of_day: true });
  const made = made_up(minutes);
  const times = [1, 2].map(() => {
    const begin = performance.now();
    const battery = Battery(5120, 2500);
    answer(yearly(home, battery, tariff, made), range, battery.capacity_wh, made.simulated);
    return performance.now() - begin;
  });
  parentPort!.postMessage(times);
}
