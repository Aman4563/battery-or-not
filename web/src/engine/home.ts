// A year in one home: what it uses, the sun it gets, and when its car is plugged in.

import { check } from "./num.ts";

/** One stay of the car. Steps count from the start of the year; leave is the first step away. */
export type Session = { arrive: number; leave: number; need_wh: number };

export type HomeYear = {
  id: string;
  /** Local time, at the start of a month, as in `meter.ts`. */
  start: number;
  minutes: number;
  /** Wh used in each step, without the car. */
  load: readonly number[];
  /** Wh made in each step by a plant of 1 kW. */
  sun: readonly number[];
  cars: readonly Session[];
  /** False in a step with a power cut. */
  grid: readonly boolean[];
  /** The parts that are made up and not measured. Anything shown to a reader must say so. */
  simulated: readonly string[];
};

/** A home's year, checked. */
export function HomeYear(given: HomeYear): HomeYear {
  const { load, sun, grid, cars, minutes } = given;
  if (load.length !== sun.length || load.length !== grid.length)
    throw new Error("every series needs the same number of steps");
  if (check(minutes) <= 0 || 60 % minutes) throw new Error("steps must divide an hour evenly");
  let end = 0;
  for (const car of cars) {
    if (!(0 <= car.arrive && car.arrive < car.leave) || check(car.need_wh) < 0)
      throw new Error("a car session must end after it starts");
    if (car.arrive < end) throw new Error("car sessions overlap or are out of order");
    end = car.leave;
  }
  if (end > load.length) throw new Error("a car session runs past the end");
  return given;
}

export type Battery = {
  /** Usable energy. */
  capacity_wh: number;
  power_w: number;
  /** Held back for power cuts. */
  keep_wh: number;
  /** Energy kept on the way in and on the way out, in parts per thousand. */
  into: number;
  out_of: number;
};

export function Battery(capacity_wh: number, power_w: number, given: Partial<Battery> = {}): Battery {
  const battery = { capacity_wh, power_w, keep_wh: 0, into: 950, out_of: 950, ...given };
  const { keep_wh, into, out_of } = battery;
  if (!(0 <= keep_wh && keep_wh <= check(battery.capacity_wh)) || check(battery.power_w) < 0)
    throw new Error("bad battery size");
  if (!(0 < into && into <= 1000 && 0 < out_of && out_of <= 1000))
    throw new Error("a battery can't give back more than it took");
  return battery;
}

export const NO_BATTERY = Battery(0, 0);
