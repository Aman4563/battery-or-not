// The tariff files are the ones Python reads. No rate is typed a second time.

import { readdirSync, readFileSync } from "node:fs";

import { parse_tariff, type Tariff } from "../src/engine/tariff.ts";

export const ROOT = new URL("../../", import.meta.url);
const TARIFFS = new URL("src/batteryornot/tariffs/", ROOT);

export function tariff_ids(): string[] {
  return readdirSync(TARIFFS)
    .filter((n) => n.endsWith(".json") && n !== "sources.json")
    .map((n) => n.replace(/\.json$/, ""))
    .sort();
}

export function load(id: string): Tariff {
  return parse_tariff(JSON.parse(readFileSync(new URL(`${id}.json`, TARIFFS), "utf8")));
}
