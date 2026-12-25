// Two homes whose year was worked out by hand, line by line, from Bihar's order: Rs 7.42 a unit, at 80%
// from 9:00 to 17:00 and at 110% from 17:00 to 23:00, and Rs 80 a month for each kW begun. The shared
// cases in `yearly.test.ts` show that both languages agree. These show that they are right.

import assert from "node:assert/strict";
import { test } from "node:test";

import { Home } from "../src/engine/bill.ts";
import { Battery, HomeYear } from "../src/engine/home.ts";
import { changed, DO_NOTHING, FILL_WHEN_CHEAP } from "../src/engine/rules.ts";
import { yearly } from "../src/engine/yearly.ts";
import { load } from "./files.ts";

const DAYS = [30, 31, 30, 31, 31, 30, 31, 30, 31, 31, 28, 31];
const [CHEAP, DEAR, NIGHT] = [59_360, 81_620, 74_200];
const A_KW = 8000;
/** It takes 4 kWh in and gives 3.2 kWh back, so that every amount below is a whole one. */
const BATTERY = Battery(4000, 2000, { into: 1000, out_of: 800 });
const BIHAR = load("bihar-ds2");
const ON_ITS_OWN = changed(FILL_WHEN_CHEAP, { car_from: null });

/** One line of a bill in paise: tenths of a kWh, at a rate in ten-thousandths of a rupee. */
const line = (tenths: number, rate: number): number => Math.round((tenths * rate) / 1000);

/** Tenths of a kWh that a day takes at each of the three prices: cheap, dear and at night. */
type Day = readonly [number, number, number];

/** The energy of a year, from what each day takes. */
function energy(day_of: (day: number) => Day): number {
  let [year, day] = [0, 0];
  for (const days of DAYS) {
    const month = [0, 0, 0];
    for (let n = 0; n < days; n += 1, day += 1)
      day_of(day).forEach((tenths, i) => (month[i]! += tenths));
    year += line(month[0]!, CHEAP) + line(month[1]!, DEAR) + line(month[2]!, NIGHT);
  }
  return year;
}

/** A year in steps of an hour, from what each hour of a day uses and whether it has a grid. */
function made(
  load_wh: (hour: number) => number,
  grid: (day: number, hour: number) => boolean,
): HomeYear {
  const hours = Array.from({ length: 365 * 24 }, (_, i) => [Math.floor(i / 24), i % 24] as const);
  return HomeYear({
    id: "by hand",
    start: Date.UTC(2026, 3, 1) / 60_000,
    minutes: 60,
    load: hours.map(([, hour]) => load_wh(hour)),
    sun: hours.map(() => 0),
    cars: [],
    grid: hours.map(([day, hour]) => grid(day, hour)),
    simulated: ["everything"],
  });
}

test("a year with power cuts", () => {
  // Every hour uses 0.2 kWh, and 1 kWh from 17:00 to 23:00. Of each three days, the first has no grid
  // from 19:00 to 21:00, and the third has none from 10:00 to 16:00.
  const dark = [[19, 21], [0, 0], [10, 16]] as const;
  const home = made(
    (hour) => (17 <= hour && hour < 23 ? 1000 : 200),
    (day, hour) => hour < dark[day % 3]![0] || hour >= dark[day % 3]![1],
  );
  const contract = Home({ phase: "single_phase", contract_w: 3000, on_time_of_day: true });
  const found = yearly(contract, BATTERY, BIHAR, home, [DO_NOTHING, ON_ITS_OWN]);

  // 75% of the contract is 2.25 kW, so three are begun. The home never draws more than 2.2.
  const fixed = 12 * 3 * A_KW;
  // Without a battery nothing is used in a cut: 2 kWh less on the first day, 1.2 less on the third.
  const idle: Day[] = [[16, 40, 20], [16, 60, 20], [4, 60, 20]];
  const nothing = energy((day) => idle[day % 3]!);
  // The battery takes 4 kWh in each day and gives 3.2 back. On the first day 1.2 of them, and on the
  // third 1.2 as well, go into the cut. They were paid for, and take nothing off the bill.
  const stored: Day[] = [[56, 20, 20], [56, 28, 20], [44, 40, 20]];
  const filled = energy((day) => stored[day % 3]!);
  assert.equal(found.length, 1);
  assert.deepEqual(found[0]!.without, {
    "do nothing": {
      cost: nothing + fixed,
      billed_wh: 122 * 7600 + 122 * 9600 + 121 * 8400,
      discharged_wh: 0,
    },
  });
  assert.deepEqual(found[0]!.battery, [
    {
      cost: filled + fixed,
      billed_wh: 122 * 9600 + 243 * 10_400,
      discharged_wh: 365 * 3200,
    },
  ]);
  assert.equal(found[0]!.cuts, true);
  assert.equal(found[0]!.contract, null);
});

test("a contract that fits comes before a battery", () => {
  // Every hour uses 0.3 kWh, and 3.5 kWh from 19:00 to 21:00, on a contract for 2 kW.
  const home = made((hour) => (hour === 19 || hour === 20 ? 3500 : 300), () => true);
  const contract = Home({ phase: "single_phase", contract_w: 2000, on_time_of_day: true });
  const found = yearly(contract, BATTERY, BIHAR, home, [DO_NOTHING, ON_ITS_OWN]);

  const used = energy(() => [24, 82, 30]);
  // On 2 kW a month costs Rs 80 for each of them, and Rs 160 for each of the two begun above. On 4 kW
  // it costs 4 x Rs 80.
  const before = used + 12 * (2 * A_KW + 2 * 2 * A_KW);
  const after = used + 12 * 4 * A_KW;
  assert.deepEqual(found[0]!.contract, {
    own_w: 2000,
    taken_w: 4000,
    peak_w: 3500,
    before,
    after,
    car_moved: false,
  });
  assert.equal(found[0]!.without["do nothing"]!.cost, after);
  // The battery gives 0.3, 0.3, 2 and 0.6 kWh from 17:00. The home then draws 2.9 kW at most, and 75%
  // of the 4 kW is the least that is billed: three begun kW.
  const filled = energy(() => [64, 50, 30]) + 12 * 3 * A_KW;
  assert.equal(found[0]!.battery[0]!.cost, filled);
  assert.equal(found[0]!.cuts, false);
});
