// How the hand-worked cases are read.

import assert from "node:assert/strict";

import { Home } from "../src/engine/bill.ts";
import { day_bounds, Readings } from "../src/engine/meter.ts";
import type { Tariff } from "../src/engine/tariff.ts";

/** An amount in rupees as printed, in paise, without going through a fraction. */
export function paise(text: string): number {
  const found = /^(-?)(\d+)(?:\.(\d{1,2}))?$/.exec(text);
  assert.ok(found, `not an amount: ${text}`);
  const [, sign, whole, part = ""] = found;
  return (sign ? -1 : 1) * (Number(whole) * 100 + Number(part.padEnd(2, "0")));
}

const wh = (units: number): number => Math.round(units * 1000);

function split(bounds: readonly number[], units: Record<string, number>): number[] {
  const by_start = new Map(
    Object.entries(units).map(([at, v]) => [Number(at.slice(0, 2)) * 60 + Number(at.slice(3)), wh(v)]),
  );
  for (const start of by_start.keys()) assert.ok(bounds.slice(0, -1).includes(start));
  return bounds.slice(0, -1).map((start) => by_start.get(start) ?? 0);
}

export function reading(tariff: Tariff, one: any): Readings {
  const bounds = day_bounds(tariff);
  return Readings({
    month: `${one.month}-01`,
    bounds,
    imported: split(bounds, one.imported),
    exported: split(bounds, one.exported),
    peak_w: wh(one.peak_kw),
    generated: one.generated === undefined ? null : wh(one.generated),
  });
}

export function home_of(one: any): Home {
  const { contract_kw = 5, solar_kw = 0, ...given } = one.home;
  return Home({ ...given, contract_w: wh(contract_kw), solar_w: wh(solar_kw) });
}
