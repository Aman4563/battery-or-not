// Run a home through a year, one step at a time, as `sim.py` does. A controller sees only a View:
// the present step, the past, and what is known in advance. What it asks for is applied within what
// the battery, the car and the grid can do. Any request that had to be changed is counted.

import { year, type Choices, type Home, type YearBill } from "./bill.ts";
import type { Battery, HomeYear, Session } from "./home.ts";
import { next_month, read_meter, type Readings, type Step } from "./meter.ts";
import { ceil_of, check, floor_of, rounded_of, sum } from "./num.ts";
import { SCALE, type Tariff } from "./tariff.ts";

/** A common home charger: 15 A at 220 V. */
export const CAR_W = 3300;
/** Our assumption for what each kWh that the car misses costs, whatever the controller. */
export const MISSED_CAR_RATE = 25 * SCALE;

export type CarView = {
  /** Still to charge. Known from the moment the car is plugged in. */
  need_wh: number;
  leaves: number;
  /** The most it can take in this step. */
  most_wh: number;
  /** The least it must take in this step to be ready in time. */
  must_wh: number;
};

/** One step that is over. */
export type Past = {
  start: number;
  load_wh: number;
  solar_wh: number;
  car_wh: number;
  battery_wh: number;
  imported_wh: number;
  exported_wh: number;
  grid: boolean;
};

/** The steps that are over, to read only. They are not the amounts that get billed. */
export type History = {
  readonly length: number;
  /** One step. An index below zero counts from the last one. */
  at(index: number): Past | undefined;
};

/** Everything a controller may know when it decides. */
export type View = {
  now: number;
  minutes: number;
  load_wh: number;
  solar_wh: number;
  grid: boolean;
  stored_wh: number;
  /** The most the battery can take from the house in this step. */
  charge_most_wh: number;
  /** The most the battery can give the house in this step. */
  discharge_most_wh: number;
  capacity_wh: number;
  /** How much of a charge the battery keeps, in parts per thousand. */
  into: number;
  car: CarView | null;
  /** Taken from the grid this month, before this step. A home can read it off its meter. */
  month_taken_wh: number;
  month_sent_wh: number;
  /** The steps that are over. It grows as the simulation goes on. */
  past: History;
};

export type Action = {
  /** Above zero charges the battery and below zero discharges it, as seen by the house. */
  battery_wh: number;
  car_wh: number;
};

export type Controller = { decide(view: View): Action };

/** A request in whole Wh, halves to the even number as in Python. Something else is an error. */
function whole(asked: number): number {
  if (typeof asked !== "number" || !Number.isFinite(asked))
    throw new Error(`a controller asked for ${asked}`);
  const up = Math.round(asked);
  const half = up - asked === 0.5 && up % 2 !== 0;
  return check(half ? up - 1 : up) || 0;
}

/**
 * What happened in each step, in one list for each amount. An object for each step of a year takes
 * longer to make than to work out.
 */
type Amounts = {
  load: number[];
  solar: number[];
  car: number[];
  battery: number[];
  imported: number[];
  exported: number[];
};

export type Run = {
  home: HomeYear;
  amounts: Amounts;
  /** Energy in the battery at the start of each step, and after the last one. */
  stored: number[];
  unserved: number[];
  wasted: number[];
  /** Steps in which a request was not carried out exactly as asked. */
  corrections: number;
  /** Energy the car still needed when it left. */
  missed_car_wh: number;
};

const step_at = (home: HomeYear, amounts: Amounts, index: number): Past => ({
  start: home.start + home.minutes * index,
  load_wh: amounts.load[index]!,
  solar_wh: amounts.solar[index]!,
  car_wh: amounts.car[index]!,
  battery_wh: amounts.battery[index]!,
  imported_wh: amounts.imported[index]!,
  exported_wh: amounts.exported[index]!,
  grid: home.grid[index]!,
});

export const steps_of = ({ home, amounts }: Run): Past[] =>
  amounts.load.map((_, index) => step_at(home, amounts, index));

export function discharged_wh(run: Run): number {
  let given = 0;
  for (const moved of run.amounts.battery) given = check(given - Math.min(moved, 0));
  return given;
}

/** What the meters saw. Each step is netted as a whole, so long steps hide some traffic. */
export function meter_steps({ home, amounts, wasted }: Run): Step[] {
  return amounts.imported.map((imported, i) => ({
    start: home.start + home.minutes * i,
    minutes: home.minutes,
    imported,
    exported: amounts.exported[i]!,
    generated: amounts.solar[i]! - wasted[i]!,
  }));
}

/** Readings by month. */
export function months(run: Run, tariff: Tariff): Readings[] {
  const by_month: Step[][] = [];
  let end = -Infinity;
  for (const step of meter_steps(run)) {
    if (step.start >= end) {
      by_month.push([]);
      end = next_month(step.start);
    }
    by_month.at(-1)!.push(step);
  }
  return by_month.map((steps) => read_meter(steps, tariff));
}

/** What the battery can move in one step, whatever is in it. */
const power_wh = (battery: Battery, minutes: number): number =>
  floor_of(battery.power_w, minutes, 60);

/** Rounded up, since `after` rounds down: the last charge then fills it exactly. */
const charge_most = (battery: Battery, stored: number, power: number): number =>
  Math.min(power, ceil_of(battery.capacity_wh - stored, 1000, battery.into));

function discharge_most(battery: Battery, stored: number, power: number, keep = true): number {
  const free = Math.max(stored - (keep ? battery.keep_wh : 0), 0);
  return Math.min(power, floor_of(free, battery.out_of, 1000));
}

/** Energy in the battery once a step's charge or discharge is done. Losses round against it. */
function after(battery: Battery, stored: number, moved: number): number {
  if (moved >= 0) return check(stored + floor_of(moved, battery.into, 1000));
  return stored - ceil_of(-moved, 1000, battery.out_of);
}

const clamp = (value: number, low: number, high: number): number =>
  Math.max(low, Math.min(value, high));

/**
 * The battery starts empty, and energy left in it at the end earns nothing. A controller that tries
 * out what is ahead can start later: with energy `stored`, and with what the grid had `taken` and
 * `sent` in the month before then.
 */
export function simulate(
  home: HomeYear,
  battery: Battery,
  solar_w: number,
  controller: Controller,
  start: { stored?: number; taken?: number; sent?: number } = {},
): Run {
  let { stored = 0, taken = 0, sent = 0 } = start;
  const { minutes } = home;
  const car_most = floor_of(CAR_W, minutes, 60);
  const power = power_wh(battery, minutes);
  const amounts: Amounts = {
    load: [],
    solar: [],
    car: [],
    battery: [],
    imported: [],
    exported: [],
  };
  const past: History = {
    get length() {
      return amounts.load.length;
    },
    at: (index) => {
      const place = index < 0 ? index + amounts.load.length : index;
      return place in amounts.load ? step_at(home, amounts, place) : undefined;
    },
  };
  const levels = [stored];
  const unserved: number[] = [];
  const wasted: number[] = [];
  let corrections = 0;
  let missed = 0;
  let need = 0;
  let next_car = 0;
  // The next start of a month. It is the first step itself where the home starts with a month.
  let month = next_month(home.start - 1);
  let session: Session | null = null;

  for (let index = 0; index < home.load.length; index += 1) {
    const load = home.load[index]!;
    const grid = home.grid[index]!;
    if (session && index === session.leave) {
      missed = check(missed + need);
      session = null;
    }
    if (home.cars[next_car]?.arrive === index) {
      session = home.cars[next_car]!;
      next_car += 1;
      need = session.need_wh;
    }
    const now = home.start + minutes * index;
    if (now === month) {
      taken = sent = 0;
      month = next_month(now);
    }
    const solar = floor_of(home.sun[index]!, solar_w, 1000);
    const have = levels[index]!;
    let car: CarView | null = null;
    let most = 0;
    let must = 0;
    if (session) {
      const left = session.leave - index;
      most = Math.min(need, car_most);
      must = clamp(need - car_most * (left - 1), 0, most);
      car = { need_wh: need, leaves: now + minutes * left, most_wh: most, must_wh: must };
    }
    const fill = charge_most(battery, have, power);
    let give = discharge_most(battery, have, power);
    const asked = controller.decide({
      now,
      minutes,
      load_wh: load,
      solar_wh: solar,
      grid,
      stored_wh: have,
      charge_most_wh: fill,
      discharge_most_wh: give,
      capacity_wh: battery.capacity_wh,
      into: battery.into,
      car,
      month_taken_wh: taken,
      month_sent_wh: sent,
      past,
    });
    const car_asked = whole(asked.car_wh);
    const battery_asked = whole(asked.battery_wh);

    let charged = 0;
    let moved = 0;
    let imported = 0;
    let exported = 0;
    if (grid) {
      charged = clamp(car_asked, must, most);
      moved = clamp(battery_asked, -give, fill);
      const net = check(load + charged + moved - solar);
      imported = Math.max(net, 0);
      exported = Math.max(-net, 0);
      unserved.push(0);
      wasted.push(0);
    } else {
      // In a cut the house runs on its battery. Without one, the solar plant shuts down too.
      const short = load - (battery.capacity_wh ? solar : 0);
      give = discharge_most(battery, have, power, false);
      moved = clamp(-short, -give, fill);
      unserved.push(Math.max(short + moved, 0));
      wasted.push(battery.capacity_wh ? Math.max(-short - moved, 0) : solar);
    }
    // In a cut nothing is asked of a controller, so asking for nothing is not a wrong request.
    const changed = asked.battery_wh !== moved || asked.car_wh !== charged;
    const asked_something = asked.battery_wh !== 0 || asked.car_wh !== 0;
    if (changed && (grid || asked_something)) corrections += 1;
    need -= charged;
    taken = check(taken + imported);
    sent = check(sent + exported);
    levels.push(after(battery, have, moved));
    amounts.load.push(load);
    amounts.solar.push(solar);
    amounts.car.push(charged);
    amounts.battery.push(moved);
    amounts.imported.push(imported);
    amounts.exported.push(exported);
  }
  if (session) missed = check(missed + need);
  return {
    home,
    amounts,
    stored: levels,
    unserved,
    wasted,
    corrections,
    missed_car_wh: missed,
  };
}

export type Score = {
  bill: YearBill;
  wear_paise: number;
  /** The energy that the car missed, at `MISSED_CAR_RATE`. */
  missed_car_paise: number;
  /** Unused credit after the last month stays out, like energy left in the battery. */
  total: number;
};

/** Wear in paise, at a rate for each kWh that the battery gave, in cuts as well. */
export const wear_cost = (discharged: number, rate: number): number =>
  rounded_of(discharged, rate, 100_000);

export const missed_car_cost = (missed: number): number =>
  rounded_of(missed, MISSED_CAR_RATE, 100_000);

/** The year's bills, plus wear for each kWh the battery gives, plus what the car missed. */
export function score(
  run: Run,
  home: Home,
  tariff: Tariff,
  wear_rate: number,
  choices?: Choices,
): Score {
  const bill = year(months(run, tariff), home, tariff, choices);
  const wear = wear_cost(discharged_wh(run), wear_rate);
  const missed = missed_car_cost(run.missed_car_wh);
  return { bill, wear_paise: wear, missed_car_paise: missed, total: sum([bill.total, wear, missed]) };
}
