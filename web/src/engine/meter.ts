// One month of meter steps as the readings that a bill needs.
//
// Times are local, with no time zone: minutes counted from the start of 1970, as if every day had
// 24 hours. So nothing depends on where the computer is.

import { check, floor_of, rounded_of, sum } from "./num.ts";
import { DAY, type Tariff, type Zone } from "./tariff.ts";

export type Step = {
  start: number;
  minutes: number;
  imported: number;
  exported: number;
  /** What the solar plant made. Null if it wasn't measured. */
  generated: number | null;
};

export type Readings = {
  /** The first day of the month, as "2026-06-01". */
  month: string;
  bounds: readonly number[];
  imported: readonly number[];
  exported: readonly number[];
  peak_w: number;
  generated: number | null;
};

export function naive(year: number, month: number, day: number, hour = 0, minute = 0): number {
  return Date.UTC(year, month - 1, day, hour, minute) / 60_000;
}

/** The day that was asked for last. Steps come day by day, and a calendar is slow to look up. */
let last = { at: NaN, year: 0, month: 0, day: 0 };

export function parts(at: number): {
  year: number;
  month: number;
  day: number;
  hour: number;
  minute: number;
} {
  const midnight = Math.floor(at / DAY) * DAY;
  if (midnight !== last.at) {
    const date = new Date(midnight * 60_000);
    last = {
      at: midnight,
      year: date.getUTCFullYear(),
      month: date.getUTCMonth() + 1,
      day: date.getUTCDate(),
    };
  }
  const minute = at - midnight;
  return {
    year: last.year,
    month: last.month,
    day: last.day,
    hour: Math.floor(minute / 60),
    minute: minute % 60,
  };
}

/** The minutes since midnight. */
export const minute_of = (at: number): number => ((at % DAY) + DAY) % DAY;

/** The start of the month after the one that this time is in. */
export function next_month(at: number): number {
  const { year, month } = parts(at);
  return naive(year, month + 1, 1);
}

export function days_in(year: number, month: number): number {
  return new Date(Date.UTC(year, month, 0)).getUTCDate();
}

export function date_of(year: number, month: number, day = 1): string {
  return `${year}-${String(month).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
}

/** Readings, checked. */
export function Readings(given: Omit<Readings, "generated"> & { generated?: number | null }): Readings {
  const readings = { ...given, generated: given.generated ?? null };
  const count = readings.bounds.length - 1;
  if (!readings.month.endsWith("-01")) throw new Error("the month is given by its first day");
  if (readings.imported.length !== count || readings.exported.length !== count)
    throw new Error("one amount is needed for each part of the day");
  const amounts = [...readings.imported, ...readings.exported, readings.peak_w];
  if (amounts.map(check).some((v) => v < 0)) throw new Error("readings can't be negative");
  const made = readings.generated;
  if (made !== null && (check(made) < 0 || used(readings) < 0))
    throw new Error("a home can't send out more than it takes in and makes");
  return readings;
}

/** Everything the home used, from the grid or its own plant. Battery losses count as use. */
export function used(readings: Readings): number {
  if (readings.generated === null)
    throw new Error("this bill needs the units that the solar plant made");
  return check(sum(readings.imported) + readings.generated - sum(readings.exported));
}

export function by_zone(
  readings: Readings,
  amounts: readonly number[],
  zones: readonly Zone[],
): Record<string, number> {
  return Object.fromEntries(
    zones.map((zone) => [
      zone.id,
      sum(
        amounts.filter((_, i) => {
          const start = readings.bounds[i]!;
          return zone.periods.some((p) => p.start <= start && start < p.end);
        }),
      ),
    ]),
  );
}

/** Every minute of the day at which a price or a solar rule changes. */
export function day_bounds(tariff: Tariff): number[] {
  const edges = new Set([0, DAY]);
  const zones = [...tariff.zones];
  for (const scheme of tariff.solar) {
    if (scheme.kind === "net_metering" && scheme.netting.kind === "scaled")
      zones.push(...scheme.netting.zones);
    if (scheme.kind === "net_billing" && scheme.peak)
      edges.add(scheme.peak.start).add(scheme.peak.end);
  }
  for (const zone of zones) for (const p of zone.periods) edges.add(p.start).add(p.end);
  return [...edges].sort((a, b) => a - b);
}

/**
 * Add up one whole calendar month. A gap or overlap is an error, since it would hide units.
 * A step that crosses a boundary is split by time, as if its energy were spread evenly.
 */
export function read_meter(steps: Iterable<Step>, tariff: Tariff): Readings {
  const ordered = [...steps];
  if (ordered.some((step, i) => i && step.start < ordered[i - 1]!.start))
    ordered.sort((a, b) => a.start - b.start);
  if (!ordered.length) throw new Error("no steps");
  const first = parts(ordered[0]!.start);
  let at = naive(first.year, first.month, 1);
  const end = at + days_in(first.year, first.month) * DAY;
  const bounds = day_bounds(tariff);
  const imported = bounds.slice(1).map(() => 0);
  const exported = bounds.slice(1).map(() => 0);
  let peak = 0;
  let made: number | null = ordered[0]!.generated === null ? null : 0;
  if (ordered.some((s) => (s.generated === null) !== (made === null) || check(s.generated ?? 0) < 0))
    throw new Error("give what the solar plant made for every step, or for none");
  for (const step of ordered) {
    if (made !== null) made = check(made + step.generated!);
    if (step.start !== at) throw new Error("a step is missing or comes twice");
    if (step.minutes <= 0 || check(step.imported) < 0 || check(step.exported) < 0)
      throw new Error("bad step");
    at += step.minutes;
    const begin = minute_of(step.start);
    if (begin + step.minutes > DAY) throw new Error("a step runs past midnight");
    for (let part = 0; part < imported.length; part += 1) {
      const before = Math.max(bounds[part]! - begin, 0);
      const after = Math.min(bounds[part + 1]! - begin, step.minutes);
      if (after <= before) continue;
      const whole = before === 0 && after === step.minutes;
      // The difference of two running totals, so the pieces add up to the step.
      const piece = (energy: number): number =>
        whole
          ? energy
          : floor_of(energy, after, step.minutes) - floor_of(energy, before, step.minutes);
      imported[part] = check(imported[part]! + piece(step.imported));
      exported[part] = check(exported[part]! + piece(step.exported));
    }
    peak = Math.max(peak, rounded_of(step.imported, 60, step.minutes));
  }
  if (at !== end) throw new Error("the steps do not end where the month ends");
  return Readings({
    month: date_of(first.year, first.month),
    bounds,
    imported,
    exported,
    peak_w: peak,
    generated: made,
  });
}
