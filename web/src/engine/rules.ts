// Simple rules, the kind that a home battery can follow without a planner, as in `rules.py`.
// Their settings are chosen on training homes only, so that a planner has a fair opponent.

import type { HomeYear } from "./home.ts";
import { days_in, minute_of, parts } from "./meter.ts";
import { ceil, ceil_of, check, floor_of } from "./num.ts";
import type { Action, View } from "./sim.ts";
import { DAY } from "./tariff.ts";

/** From one minute of the day to another. It may run past midnight. */
export type Window = readonly [number, number];

const ALL_DAY: Window = [0, DAY];
const EVENING = 17 * 60;

function inside(minute: number, [start, end]: Window): boolean {
  return start <= end ? start <= minute && minute < end : minute >= start || minute < end;
}

export type Settings = {
  name: string;
  /** Spare sun goes into the battery. What the home can't store is exported. */
  battery: boolean;
  /** Between 17:00 and this time the car waits. Null charges it at once. */
  car_from: number | null;
  /** Charge the car evenly until it leaves, and not as fast as it can. */
  spread_car: boolean;
  /** Hold the draw from the grid under this. The car slows down, and the battery helps. */
  draw_most_w: number | null;
  /** When the battery may serve the home. */
  give: Window;
  /** Whether the battery may charge the car. */
  feeds_car: boolean;
  /** In that window, discharge at full power and export what the home doesn't use. */
  export: boolean;
  /** When to fill the battery from the grid. */
  fill: Window | null;
  /** How full to make it from the grid. */
  fill_to_percent: number;
  /**
   * Watch the month. Fill from the grid only while the home is on course to use more units than
   * this, and export stored energy only while it is not.
   */
  units: number | null;
  /** Count units taken less units sent. */
  net_units: boolean;
};

export type Rule = Settings & {
  decide(view: View): Action;
  /** The rule without its methods. */
  fields(): Settings;
  /** The settings in words. */
  readonly settings: string;
};

export function Rule(given: Pick<Settings, "name"> & Partial<Settings>): Rule {
  const fields: Settings = {
    battery: false,
    car_from: null,
    spread_car: false,
    draw_most_w: null,
    give: ALL_DAY,
    feeds_car: true,
    export: false,
    fill: null,
    fill_to_percent: 100,
    units: null,
    net_units: false,
    ...given,
  };
  return {
    ...fields,
    fields: () => ({ ...fields }),
    decide: (view) => decide(fields, view),
    get settings() {
      return in_words(fields);
    },
  };
}

/** The rule with some of its settings changed. */
export const changed = (rule: Rule, changes: Partial<Settings>): Rule =>
  Rule({ ...rule.fields(), ...changes });

function decide(rule: Settings, view: View): Action {
  if (!view.grid) return { battery_wh: 0, car_wh: 0 };
  const minute = minute_of(view.now);
  const most = rule.draw_most_w === null ? null : floor_of(rule.draw_most_w, view.minutes, 60);
  const own = view.load_wh - view.solar_wh;
  const car = car_wh(rule, view, minute, most === null ? null : Math.max(most - own, 0));
  if (!rule.battery) return { battery_wh: 0, car_wh: car };
  const net = check(own + car);
  const serving = inside(minute, rule.give);
  const over = rule.units === null || month_end_units(rule, view) > rule.units;
  if (rule.export && serving && (rule.units === null || !over))
    return { battery_wh: -view.discharge_most_wh || 0, car_wh: car };
  let fill = Math.max(-net, 0);
  if (rule.fill && over && inside(minute, rule.fill)) {
    const room = floor_of(view.capacity_wh, rule.fill_to_percent, 100) - view.stored_wh;
    // What has to be bought to store that much, as some is lost on the way in.
    let wanted = ceil_of(room, 1000, view.into);
    if (most !== null) wanted = Math.min(wanted, most - net);
    fill = Math.max(fill, wanted);
  }
  if (fill > 0) return { battery_wh: Math.min(fill, view.charge_most_wh), car_wh: car };
  let need = serving ? net : 0;
  if (most !== null) need = Math.max(need, net - most);
  if (!rule.feeds_car) need = Math.min(need, own);
  return { battery_wh: -Math.min(Math.max(need, 0), view.discharge_most_wh) || 0, car_wh: car };
}

function car_wh(rule: Settings, view: View, minute: number, room: number | null): number {
  if (!view.car) return 0;
  let car = view.car.most_wh;
  if (rule.car_from !== null && inside(minute, [EVENING, rule.car_from])) {
    car = 0;
  } else if (rule.spread_car) {
    // The car leaves at the end of a step, so this is a whole number of steps.
    const left = (view.car.leaves - view.now) / view.minutes;
    car = Math.min(car, ceil(view.car.need_wh, left));
  }
  if (room !== null) car = Math.min(car, room);
  return Math.max(car, view.car.must_wh);
}

/**
 * The units that this month will end with, at its pace so far. The one fraction in the engine: it
 * is divided in the same order as in Python, on numbers held exactly, so both get the same value.
 */
function month_end_units(rule: Settings, view: View): number {
  const at = parts(view.now);
  const minutes = ((at.day - 1) * 24 + at.hour) * 60 + at.minute;
  if (!minutes) return 0;
  const used = view.month_taken_wh - (rule.net_units ? view.month_sent_wh : 0);
  const whole = days_in(at.year, at.month) * DAY;
  return check(used * whole) / minutes / 1000;
}

function in_words(rule: Settings): string {
  const clock = (at: number): string =>
    `${String(Math.floor(at / 60) % 24).padStart(2, "0")}:${String(at % 60).padStart(2, "0")}`;
  const said: string[] = [];
  if (rule.car_from !== null) said.push(`car waits from 17:00 to ${clock(rule.car_from)}`);
  if (rule.spread_car) said.push("car charged evenly");
  if (rule.draw_most_w !== null) said.push(`grid draw held under ${rule.draw_most_w / 1000} kW`);
  if (rule.battery && (rule.give[0] !== ALL_DAY[0] || rule.give[1] !== ALL_DAY[1]))
    said.push(`battery serves ${clock(rule.give[0])} to ${clock(rule.give[1])}`);
  if (rule.battery && !rule.feeds_car) said.push("battery never feeds the car");
  if (rule.fill)
    said.push(
      `fills to ${rule.fill_to_percent}% from ${clock(rule.fill[0])} to ${clock(rule.fill[1])}`,
    );
  if (rule.units !== null)
    said.push(`watches for ${rule.units} ${rule.net_units ? "net units" : "units"} a month`);
  return said.join(", ") || "no settings";
}

export const CAR_TIMES: readonly (number | null)[] = [null, 22 * 60, 23 * 60, 0, 2 * 60];
export const EVENINGS: readonly Window[] = [17, 18].flatMap((start) =>
  [22, 23, 24, 6].map((end): Window => [start * 60, end * 60]),
);
export const FILLS: readonly Window[] = [
  [9 * 60, 17 * 60],
  [6 * 60, 18 * 60],
  [0, 6 * 60],
];
export const DRAWS = [null, 2000, 3000, 4000];
export const FILL_LEVELS = [100, 75, 50, 25];
export const UNITS = [250, 100, 300, 400, 500];

export const DO_NOTHING = Rule({ name: "do nothing" });
export const CAR_LATER = Rule({ name: "charge the car later", car_from: 22 * 60 });
export const STORE_SUN = Rule({ name: "store spare sun", battery: true });
export const SAVE_FOR_PEAK = Rule({
  name: "save the battery for the evening",
  battery: true,
  give: EVENINGS[0]!,
});
export const EXPORT_AT_PEAK = changed(SAVE_FOR_PEAK, { name: "export in the evening", export: true });
export const FILL_WHEN_CHEAP = changed(SAVE_FOR_PEAK, {
  name: "fill from the grid when cheap",
  fill: FILLS[0]!,
});
export const FILL_AND_EXPORT = changed(FILL_WHEN_CHEAP, {
  name: "fill when cheap, export at peak",
  export: true,
});
export const WATCH_UNITS = changed(FILL_AND_EXPORT, { name: "watch the month's units", units: UNITS[0]! });
export const RULES: readonly Rule[] = [
  DO_NOTHING,
  CAR_LATER,
  STORE_SUN,
  SAVE_FOR_PEAK,
  EXPORT_AT_PEAK,
  FILL_WHEN_CHEAP,
  FILL_AND_EXPORT,
  WATCH_UNITS,
];

/** The rule with every mix of car time and battery hours that it can have. */
function hours(rule: Rule): Rule[] {
  if (rule.name === DO_NOTHING.name) return [rule];
  const all_day = rule.give[0] === ALL_DAY[0] && rule.give[1] === ALL_DAY[1];
  const gives = all_day ? [rule.give] : EVENINGS;
  const fills = rule.fill ? FILLS : [null];
  return CAR_TIMES.flatMap((car_from) =>
    gives.flatMap((give) => fills.map((fill) => changed(rule, { car_from, give, fill }))),
  );
}

/** For each other setting that the rule can have, a way to list its values. */
function others(rule: Rule): ((r: Rule) => Rule[])[] {
  if (rule.name === DO_NOTHING.name) return [];
  const found: ((r: Rule) => Rule[])[] = [
    (r) => [false, true].map((spread_car) => changed(r, { spread_car })),
    (r) => DRAWS.map((draw_most_w) => changed(r, { draw_most_w })),
  ];
  if (rule.battery) found.push((r) => [true, false].map((feeds_car) => changed(r, { feeds_car })));
  if (rule.fill)
    found.push((r) => FILL_LEVELS.map((fill_to_percent) => changed(r, { fill_to_percent })));
  if (rule.units !== null)
    found.push((r) =>
      UNITS.flatMap((units) => [false, true].map((net_units) => changed(r, { units, net_units }))),
    );
  return found;
}

/**
 * The cheapest settings of each rule over the training homes. It is given no other home. The cost is
 * a home's yearly cost under a rule, in paise.
 */
export function tune(
  training: readonly HomeYear[],
  cost: (rule: Rule, home: HomeYear) => number,
  rules: readonly Rule[] = RULES,
): Map<string, Rule> {
  if (!training.length) throw new Error("no training homes");
  const known = new Map<string, number>();
  const total = (rule: Rule): number => {
    const key = JSON.stringify(rule.fields());
    let found = known.get(key);
    if (found === undefined) {
      found = training.reduce((sum, home) => check(sum + cost(rule, home)), 0);
      known.set(key, found);
    }
    return found;
  };
  // The first of the cheapest, as in Python.
  const cheapest = (options: Rule[]): Rule =>
    options.reduce((best, one) => (total(one) < total(best) ? one : best));

  const best = new Map<string, Rule>();
  for (const rule of rules) {
    let now = rule;
    for (;;) {
      const before = now;
      now = cheapest([now, ...hours(now)]);
      for (const values of others(rule)) now = cheapest([now, ...values(now)]);
      if (total(now) >= total(before)) break;
    }
    best.set(rule.name, now);
  }
  return best;
}
