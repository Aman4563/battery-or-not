// A home's electricity bill from its meter readings, as `bill.py` works it out. Money is in whole
// paise and energy in whole Wh. Each line is rounded half up to a paisa.

import { by_zone, date_of, day_bounds, days_in, used, type Readings } from "./meter.ts";
import { ceil, ceil_of, check, floor_of, rounded_of, sum } from "./num.ts";
import type {
  Cites,
  FixedByDemand,
  GridSupport,
  Missing,
  NetBilling,
  NetMetering,
  Phase,
  Scheme,
  State,
  Tariff,
} from "./tariff.ts";

/** Wh times a rate, divided by this, is paise. */
const WH_RATE = 100_000;
/** A rate divided by this is paise. */
const RATE = 100;

export type Home = {
  phase: Phase;
  contract_w: number;
  solar_w: number;
  scheme: string | null;
  prepaid: boolean;
  urban: boolean;
  /** Whether the supplier bills this home by time of day. */
  on_time_of_day: boolean;
  /** Whether a home with solar chose the fixed charge on its connected load, where it can. */
  fixed_per_kw: boolean;
  /** Whether its plant is from before the day its scheme treats plants as new. */
  earlier_solar: boolean;
};

export function Home(given: Pick<Home, "phase" | "contract_w"> & Partial<Home>): Home {
  const home: Home = {
    solar_w: 0,
    scheme: null,
    prepaid: false,
    urban: false,
    on_time_of_day: false,
    fixed_per_kw: false,
    earlier_solar: false,
    ...given,
  };
  if (check(home.contract_w) <= 0 || check(home.solar_w) < 0)
    throw new Error("loads and solar sizes must be positive");
  if (Boolean(home.solar_w) !== (home.scheme !== null))
    throw new Error("a home with solar needs a scheme, and only a home with solar has one");
  return home;
}

/** Which way to read the rules where the documents leave it open. See `ways`. */
export type Choices = {
  cancel_first: "dear" | "cheap";
  unknown_year_end: "last_known" | "nothing";
  grid_support: "billed" | "not_yet";
  march_charge: "not_taken" | "taken";
  kept_from: "all_exports" | "after_netting";
};

export function Choices(given: Partial<Choices> = {}): Choices {
  return {
    cancel_first: "dear",
    unknown_year_end: "last_known",
    grid_support: "billed",
    march_charge: "not_taken",
    kept_from: "all_exports",
    ...given,
  };
}

/** One reading in words. */
export function in_words(choices: Choices): string {
  const plain = (value: string): string => value.replaceAll("_", " ");
  return (
    `solar units cancel ${choices.cancel_first} hours first; ` +
    `unknown year-end rate: ${plain(choices.unknown_year_end)}; ` +
    `grid support charge: ${plain(choices.grid_support)}; ` +
    `banking charge in March: ${plain(choices.march_charge)}; ` +
    `units kept from: ${plain(choices.kept_from)}`
  );
}

/** What a solar home carries from one bill to the next. */
export type Bank = { wh: number; paise: number };

export function Bank(wh = 0, paise = 0): Bank {
  return { wh: check(wh), paise: check(paise) };
}

export type Kind = "energy" | "per_unit" | "fixed" | "rent" | "duty" | "grid_support" | "solar";

export type Line = {
  kind: Kind;
  label: string;
  quantity: number;
  unit: "Wh" | "month" | "kW" | "paise";
  /** In ten-thousandths of a rupee for each kWh, month or kW. Null where there isn't one. */
  rate: number | null;
  paise: number;
  cite: Cites;
};

export type Bill = {
  month: string;
  lines: Line[];
  total: number;
  billed_wh: number;
  bank: Bank;
  /** The state of the solar rule used, or of the tariff for a home without solar. */
  rule: State;
  choices: Choices;
  missing: readonly Missing[];
};

export type YearBill = { bills: Bill[]; settlements: Line[]; bank: Bank; total: number };

function line(
  kind: Kind,
  label: string,
  quantity: number,
  unit: Line["unit"],
  rate: number | null,
  paise: number,
  cite: Cites,
): Line {
  return { kind, label, quantity, unit, rate, paise, cite };
}

const energy_line = (kind: Kind, label: string, wh: number, rate: number, cite: Cites): Line =>
  line(kind, label, wh, "Wh", rate, rounded_of(wh, rate, WH_RATE), cite);

const monthly_line = (kind: Kind, label: string, rate: number, cite: Cites): Line =>
  line(kind, label, 1, "month", rate, rounded_of(rate, 1, RATE), cite);

const charged = (lines: readonly Line[]): number => sum(lines.map((l) => l.paise));

function check_time_of_day(home: Home, tariff: Tariff): void {
  if (tariff.time_of_day?.required && !home.on_time_of_day)
    throw new Error(`${tariff.id} bills every home by time of day`);
}

/** The home's solar scheme. It is an error if the scheme isn't for this home or month. */
export function scheme_of(home: Home, tariff: Tariff, month: string | null = null): Scheme | null {
  if (home.scheme === null) return null;
  const scheme = tariff.solar.find((s) => s.id === home.scheme);
  if (!scheme) throw new Error(`${tariff.id} has no solar scheme '${home.scheme}'`);
  const why = outside(home, scheme, month);
  if (why) throw new Error(`${scheme.id} ${why}`);
  return scheme;
}

function outside(home: Home, scheme: Scheme, month: string | null): string | null {
  const { limits: rule } = scheme;
  const { solar_w: plant, contract_w: load } = home;
  const stays = home.earlier_solar && rule.earlier_plants_stay;
  if (month && month < rule.starts) return `starts on ${rule.starts}`;
  if (rule.min_kw && plant < rule.min_kw * 1000)
    return `needs a plant of at least ${rule.min_kw} kW`;
  if (rule.max_kw && !stays && plant > rule.max_kw * 1000)
    return `allows a plant of up to ${rule.max_kw} kW`;
  const most = rule.max_kw_single_phase;
  if (most && home.phase === "single_phase" && plant > most * 1000)
    return `allows a plant of up to ${most} kW on a single-phase supply`;
  if (rule.within_load && !stays && plant > load)
    return "does not allow a plant larger than the home's load";
  if (rule.max_load_kw && load > rule.max_load_kw * 1000)
    return `is for homes with a load of up to ${rule.max_load_kw} kW`;
  return null;
}

/**
 * Every reading of the unsettled rules that could give this home a different bill. An answer has to
 * hold for all of them, or it depends on the reading.
 */
export function ways(home: Home, tariff: Tariff, month: string): [Home, Choices][] {
  check_time_of_day(home, tariff);
  const own = scheme_of(home, tariff, month);
  if (own === null) return [[home, Choices()]];
  const schemes: Scheme[] = [own];
  if (own.status.state !== "in_force" && own.kind === "net_metering") {
    for (const other of tariff.solar) {
      if (other.kind !== "net_metering" || other.id === own.id || month < other.limits.starts)
        continue;
      const why = outside(home, other, month);
      if (why) throw new Error(`can't check this home under every set of rules: ${other.id} ${why}`);
      schemes.push(other);
    }
  }
  const found: [Home, Choices][] = [];
  for (const scheme of schemes) {
    let order: Choices["cancel_first"][] = ["dear"];
    let end: Choices["unknown_year_end"][] = ["last_known"];
    let support: Choices["grid_support"][] = ["billed"];
    let march: Choices["march_charge"][] = ["not_taken"];
    if (scheme.kind === "net_metering") {
      if (home.on_time_of_day && scheme.time_of_day && scheme.netting.kind !== "same_zone")
        order = ["dear", "cheap"];
      if (scheme.year_end.kind === "unknown") end = ["last_known", "nothing"];
      if (grid_support_rule(home, scheme)?.condition) support = ["billed", "not_yet"];
      if (scheme.netting.kind === "scaled" && scheme.netting.monthly_charge_percent)
        march = ["not_taken", "taken"];
    }
    const one = { ...home, scheme: scheme.id };
    for (const cancel_first of order)
      for (const unknown_year_end of end)
        for (const grid_support of support)
          for (const march_charge of march) {
            const choices = Choices({ cancel_first, unknown_year_end, grid_support, march_charge });
            found.push([one, choices]);
            if (grid_support === "not_yet" && !home.earlier_solar)
              found.push([one, { ...choices, kept_from: "after_netting" }]);
          }
  }
  return found;
}

/** Use banked units against imports, zone by zone. Percent is what one banked unit is worth. */
function cancel(
  need: Record<string, number>,
  pool: number,
  order: readonly string[],
  percent: Record<string, number>,
): [Record<string, number>, number] {
  const left = { ...need };
  for (const zone of order) {
    const worth = floor_of(pool, percent[zone]!, 100);
    if (worth >= left[zone]!) {
      pool -= ceil_of(left[zone]!, 100, percent[zone]!);
      left[zone] = 0;
    } else {
      left[zone]! -= worth;
      pool = 0;
    }
  }
  return [left, pool];
}

/** The parts of the day in the order that solar units cancel them, by their price. */
function by_price(tariff: Tariff, choices: Choices): string[] {
  const change = tariff.time_of_day;
  const prices: Record<string, number> = {};
  for (const zone of tariff.zones) prices[zone.id] = 0;
  if (change) Object.assign(prices, change.kind === "percent" ? change.percent : change.per_unit);
  const sign = choices.cancel_first === "dear" ? -1 : 1;
  return Object.keys(prices).sort((a, b) => sign * prices[a]! - sign * prices[b]!);
}

type Netted = {
  /** Left to bill, in each tariff zone. */
  units: Record<string, number>;
  bank: number;
  /** Cancelled by banked or left-over units outside the solar hours. */
  used_later: number;
  /** Kept by the supplier out of what the home sent to the grid. */
  kept: number;
};

/** Set exports, and units from earlier bills, against imports. */
function net(
  readings: Readings,
  home: Home,
  tariff: Tariff,
  scheme: NetMetering,
  bank: number,
  choices: Choices,
): Netted {
  const rule = scheme.netting;
  const ranked = by_price(tariff, choices);
  const zones = rule.kind === "scaled" ? rule.zones : tariff.zones;
  let into: Record<string, number> = Object.fromEntries(zones.map((z) => [z.id, 100]));
  let out = { ...into };
  let order: readonly string[] = ranked;
  if (rule.kind === "scaled") {
    order = rule.use_order;
    if (home.solar_w > rule.unscaled_up_to_kw * 1000) [into, out] = [rule.into_bank, rule.out_of_bank];
  } else if (rule.kind === "same_zone") {
    order = [rule.rest_counts_as];
  }
  let exported_parts = readings.exported;
  const support = grid_support_rule(home, scheme);
  const until_then = support && !home.earlier_solar ? support.until_then : null;
  let percent = 0;
  if (until_then && choices.grid_support === "not_yet") percent = until_then.percent_of_exports;
  if (choices.kept_from === "all_exports")
    exported_parts = exported_parts.map((wh) => wh - rounded_of(wh, percent, 100));
  let kept = sum(readings.exported) - sum(exported_parts);
  const imported = by_zone(readings, readings.imported, zones);
  const exported = by_zone(readings, exported_parts, zones);
  const ids = Object.keys(imported);
  const need = Object.fromEntries(ids.map((z) => [z, Math.max(imported[z]! - exported[z]!, 0)]));
  const spare = Object.fromEntries(ids.map((z) => [z, Math.max(exported[z]! - imported[z]!, 0)]));
  if (choices.kept_from === "after_netting") {
    // Without time-of-day prices the whole month is one block of hours.
    let left_over = Object.values(spare);
    if (!home.on_time_of_day)
      left_over = [Math.max(sum(Object.values(exported)) - sum(Object.values(imported)), 0)];
    kept = sum(left_over.map((wh) => rounded_of(wh, percent, 100)));
  }
  let pool = check(bank + sum(ids.map((z) => floor_of(spare[z]!, into[z]!, 100))));
  if (choices.kept_from === "after_netting") pool -= kept;
  const [left, rest] = cancel(need, pool, order, out);
  const used_later = sum(ids.filter((z) => z !== "solar").map((z) => need[z]! - left[z]!));
  if (rule.kind !== "scaled") return { units: left, bank: rest, used_later, kept };
  // The solar rule has its own hours. Take what was cancelled in each of them from the parts of
  // the day in order of price, so that time-of-day prices can still be applied.
  const units: Record<string, number> = Object.fromEntries(ranked.map((z) => [z, 0]));
  for (const zone of zones) {
    const inside = readings.imported.map((wh, i) => {
      const start = readings.bounds[i]!;
      return zone.periods.some((p) => p.start <= start && start < p.end) ? wh : 0;
    });
    let gone = imported[zone.id]! - left[zone.id]!;
    const drawn = by_zone(readings, inside, tariff.zones);
    for (const part of ranked) {
      const taken = Math.min(gone, drawn[part]!);
      units[part] = check(units[part]! + drawn[part]! - taken);
      gone -= taken;
    }
  }
  return { units, bank: rest, used_later, kept };
}

function unit_lines(
  units: Record<string, number>,
  home: Home,
  tariff: Tariff,
  allowed: boolean,
): Line[] {
  const { units: prices, time_of_day: change } = tariff;
  const total = sum(Object.values(units));
  const limit = prices.each_slab.at(-1)!.up_to;
  const slabs: [number, number, string][] = [];
  if (limit !== null && total > limit * 1000) {
    const slab = prices.whole_period.find((s) => s.up_to === null || total <= s.up_to * 1000)!;
    slabs.push([total, slab.rate, "Units, one rate for all"]);
  } else {
    let low = 0;
    for (const slab of prices.each_slab) {
      const high = slab.up_to === null ? total : Math.min(total, slab.up_to * 1000);
      if (high > low) {
        slabs.push([high - low, slab.rate, `Units above ${Math.floor(low / 1000)}`]);
        low = high;
      }
    }
  }
  const active =
    change !== null &&
    allowed &&
    home.on_time_of_day &&
    (change.phases === "any" || home.phase === "three_phase") &&
    (change.above_units === null || total > change.above_units * 1000);
  const plain = () =>
    slabs.map(([wh, rate, label]) => energy_line("energy", label, wh, rate, prices.cite));
  if (!change || !active || !slabs.length) return plain();
  const cite = [...prices.cite, ...change.cite];
  if (change.kind === "per_unit") {
    const lines = plain();
    for (const [zone, rate] of Object.entries(change.per_unit))
      if (rate && units[zone]) {
        const label = `Time-of-day change, ${zone}`;
        lines.push(energy_line("energy", label, units[zone]!, rate, change.cite));
      }
    return lines;
  }
  if (slabs.length > 1)
    throw new Error("a percentage by time of day needs a single rate for the month");
  const lines: Line[] = [];
  for (const [zone, percent] of Object.entries(change.percent)) {
    if (!units[zone]) continue;
    const scaled = slabs[0]![1] * percent;
    if (scaled % 100) throw new Error("the time-of-day rate is not a whole number of rate units");
    const label = `Units, ${zone.replaceAll("_", " ")}, ${percent}% of the rate`;
    lines.push(energy_line("energy", label, units[zone]!, scaled / 100, cite));
  }
  return lines;
}

/** Whether a month with this draw pays the higher rate for demand above the contract. */
export const above_contract = (peak_w: number, contract_w: number, charge: FixedByDemand): boolean =>
  check(peak_w * 100) > check(contract_w * charge.excess_above_percent_of_contract);

/** The smallest contract in whole kW that this draw is not above, in W. */
export const fitting_contract = (peak_w: number, charge: FixedByDemand): number =>
  ceil(check(peak_w * 100), 1000 * charge.excess_above_percent_of_contract) * 1000;

function fixed_lines(total: number, readings: Readings, home: Home, tariff: Tariff): Line[] {
  const charge = tariff.fixed;
  if (charge.kind === "by_units") {
    let cite = charge.cite;
    if (home.scheme && charge.solar) {
      cite = charge.solar.cite;
      if (home.fixed_per_kw) {
        const kw = ceil(home.contract_w, 1000);
        const rate = charge.solar.or_per_kw;
        const amount = rounded_of(kw, rate, RATE);
        return [line("fixed", "Fixed charge on load", kw, "kW", rate, amount, cite)];
      }
      total = used(readings);
    }
    const row = charge.rows.find((r) => r.up_to === null || total <= r.up_to * 1000)!;
    return [monthly_line("fixed", "Fixed charge", row[home.phase], cite)];
  }
  if (charge.kind === "by_phase") {
    const lines = [monthly_line("fixed", "Fixed charge", charge[home.phase], charge.cite)];
    const blocks = ceil(Math.max(home.contract_w - 10_000, 0), 10_000);
    if (blocks && home.phase === "three_phase") {
      const rate = check(charge.per_10_kw_above_10_kw * blocks);
      lines.push(monthly_line("fixed", "Fixed charge for load above 10 kW", rate, charge.cite));
    }
    if (home.urban)
      lines.push(monthly_line("fixed", "Urban charge", charge.urban, charge.cite));
    return lines;
  }

  const demand = (label: string, kw: number, rate: number): Line =>
    line("fixed", label, kw, "kW", rate, rounded_of(kw, rate, RATE), charge.cite);

  const { contract_w: contract } = home;
  const peak = readings.peak_w;
  if (above_contract(peak, contract, charge))
    return [
      demand("Demand charge", ceil(contract, 1000), charge.per_kw),
      demand(
        "Demand above contract",
        ceil(peak - contract, 1000),
        charge.per_kw * charge.excess_multiplier,
      ),
    ];
  // In W times 100, so that the share of the contract stays exact.
  const billed = Math.max(check(peak * 100), check(contract * charge.least_percent_of_contract));
  return [demand("Demand charge", ceil(billed, 100_000), charge.per_kw)];
}

export function grid_support_rule(home: Home, scheme: NetMetering): GridSupport | null {
  const rule = scheme.grid_support;
  if (!rule) return null;
  const size = rule.size_of === "plant" ? home.solar_w : home.contract_w;
  return size > rule.above_kw * 1000 ? rule : null;
}

function grid_support_lines(units: number, rule: GridSupport): Line[] {
  const lines: Line[] = [];
  let low = 0;
  for (const slab of rule.rates) {
    const high = slab.up_to === null ? units : Math.min(units, slab.up_to * 1000);
    if (high > low) {
      const label = `Grid support charge, units above ${Math.floor(low / 1000)}`;
      lines.push(energy_line("grid_support", label, high - low, slab.rate, rule.cite));
      low = high;
    }
  }
  return lines;
}

/** The gaps in the tariff file that touch this home. */
function missing_for(home: Home, tariff: Tariff, scheme: Scheme | null): Missing[] {
  const net_metering = scheme?.kind === "net_metering" ? scheme : null;
  const skip = new Set<string>();
  if (!net_metering || net_metering.year_end.kind !== "unknown") skip.add("year_end");
  if (!net_metering || !grid_support_rule(home, net_metering)) skip.add("grid_support");
  return tariff.missing.filter((gap) => !skip.has(gap.about) && gap_applies(gap, home));
}

/** Whether the home is one that the text of the item is about. */
function gap_applies(gap: Missing, home: Home): boolean {
  if (gap.only === "homes_without_solar" && home.scheme) return false;
  return home.contract_w > (gap.above_load_kw ?? 0) * 1000;
}

/** The bill for one calendar month. */
export function bill(
  readings: Readings,
  home: Home,
  tariff: Tariff,
  bank: Bank = Bank(),
  choices: Choices = Choices(),
): Bill {
  const year_number = Number(readings.month.slice(0, 4));
  const month_number = Number(readings.month.slice(5, 7));
  const last = date_of(year_number, month_number, days_in(year_number, month_number));
  if (!(applies_on(tariff, readings.month) && applies_on(tariff, last)))
    throw new Error(`${tariff.id} does not cover ${month_name(readings.month)}`);
  if (String(readings.bounds) !== String(day_bounds(tariff)))
    throw new Error("these readings were taken for another tariff");
  check_time_of_day(home, tariff);
  const scheme = scheme_of(home, tariff, readings.month);
  if (scheme === null && (readings.exported.some(Boolean) || bank.wh || bank.paise))
    throw new Error("a home without a solar scheme can't export or bank units");
  if (scheme?.kind === "net_billing" && bank.wh)
    throw new Error("a home on net billing banks money, not units");

  let banked = bank.wh;
  let used_later = 0;
  let kept = 0;
  let units: Record<string, number>;
  if (scheme?.kind === "net_metering") {
    ({ units, bank: banked, used_later, kept } = net(
      readings,
      home,
      tariff,
      scheme,
      bank.wh,
      choices,
    ));
  } else {
    units = by_zone(readings, readings.imported, tariff.zones);
  }
  const total = sum(Object.values(units));

  const allowed = scheme?.kind !== "net_metering" || scheme.time_of_day;
  const lines = unit_lines(units, home, tariff, allowed);
  for (const item of tariff.per_unit)
    if (total && (item.only === "everyone" || home.prepaid))
      lines.push(energy_line("per_unit", item.label, total, item.rate, item.cite));
  lines.push(...fixed_lines(total, readings, home, tariff));
  for (const rent of tariff.meter_rent)
    if (rent.only === "everyone" || scheme)
      lines.push(monthly_line("rent", rent.label, rent[home.phase], rent.cite));
  if (tariff.duty) {
    const on = tariff.duty.on === "energy" ? ["energy"] : ["energy", "per_unit", "fixed"];
    const base = charged(lines.filter((l) => on.includes(l.kind)));
    if (base) {
      const label = `Electricity duty, ${tariff.duty.percent}%`;
      const amount = rounded_of(base, tariff.duty.percent, 100);
      lines.push(line("duty", label, base, "paise", null, amount, tariff.duty.cite));
    }
  }

  const support = scheme?.kind === "net_metering" ? grid_support_rule(home, scheme) : null;
  if (support && (support.condition === null || choices.grid_support === "billed")) {
    if (support.units === "all_units_made") {
      if (readings.generated === null)
        throw new Error("this bill needs the units that the solar plant made");
      used_later = readings.generated;
    }
    lines.push(...grid_support_lines(used_later, support));
  }
  if (support?.until_then && kept) {
    const label = `Units kept by the supplier, ${support.until_then.percent_of_exports}% of exports`;
    lines.push(line("grid_support", label, kept, "Wh", null, 0, support.until_then.cite));
  }

  let credit = bank.paise;
  if (scheme?.kind === "net_billing") {
    lines.push(...export_lines(readings, scheme));
  } else if (scheme?.kind === "net_metering" && scheme.netting.kind === "scaled") {
    if (scheme.netting.surplus_pays_charges) {
      const [paid, rest] = use_surplus(charged(lines), banked, home, scheme);
      banked = rest;
      if (paid) lines.push(paid);
    }
    if (month_number !== 3 || choices.march_charge === "taken")
      banked -= rounded_of(banked, scheme.netting.monthly_charge_percent, 100);
  }
  let due = charged(lines);
  const spent = Math.min(credit, Math.max(due, 0));
  if (spent && scheme) {
    const label = "Credit from earlier bills";
    lines.push(line("solar", label, spent, "paise", null, -spent, scheme.cite));
    credit -= spent;
    due -= spent;
  }
  if (due < 0 && scheme) {
    const label = "Credit moved to the next bill";
    lines.push(line("solar", label, -due, "paise", null, -due, scheme.cite));
    credit -= due;
  }
  return {
    month: readings.month,
    lines,
    total: charged(lines),
    billed_wh: total,
    bank: Bank(banked, credit),
    rule: scheme ? scheme.status.state : tariff.status.state,
    choices,
    missing: missing_for(home, tariff, scheme),
  };
}

function export_lines(readings: Readings, scheme: NetBilling): Line[] {
  const at = scheme.peak;
  const peak = at
    ? sum(
        readings.exported.filter((_, i) => {
          const start = readings.bounds[i]!;
          return at.start <= start && start < at.end;
        }),
      )
    : 0;
  const lines: Line[] = [];
  const rest = sum(readings.exported) - peak;
  if (rest)
    lines.push(energy_line("solar", "Units exported", rest, -scheme.export_rate, scheme.cite));
  if (at && peak) {
    const rate = rounded_of(scheme.export_rate, at.percent, 100);
    lines.push(energy_line("solar", "Units exported at peak hours", peak, -rate, at.cite));
  }
  return lines;
}

function surplus_rate(home: Home, scheme: NetMetering): number | null {
  const end = scheme.year_end;
  if (home.earlier_solar && end.rate_for_earlier_homes !== null) return end.rate_for_earlier_homes;
  return end.rate;
}

/** Surplus units pay the month's charges, at the rate for unused units. */
function use_surplus(
  charges: number,
  banked: number,
  home: Home,
  scheme: NetMetering,
): [Line | null, number] {
  const rate = surplus_rate(home, scheme);
  if (!banked || !rate) return [null, banked];
  const spent = Math.min(banked, ceil_of(charges, WH_RATE, rate));
  const value = Math.min(charges, rounded_of(spent, rate, WH_RATE));
  const label = "Surplus units used to pay the charges";
  return [line("solar", label, spent, "Wh", -rate, -value, scheme.cite), banked - spent];
}

/** What happens on 31 March to units and credit that were not used. */
export function settle(
  bank: Bank,
  home: Home,
  tariff: Tariff,
  choices: Choices = Choices(),
): Line[] {
  const scheme = scheme_of(home, tariff);
  const lines: Line[] = [];
  if (scheme?.kind === "net_metering" && bank.wh) {
    const end = scheme.year_end;
    let rate = surplus_rate(home, scheme);
    let cite = end.cite;
    let label = "Unused units, paid";
    if (end.last && choices.unknown_year_end === "last_known") {
      rate = end.last.rate;
      cite = end.last.cite;
      label = `Unused units, paid at the rate for ${end.last.year}`;
    }
    if (rate !== null) {
      lines.push(energy_line("solar", label, bank.wh, -rate, cite));
    } else {
      const why = end.kind === "lapses" ? "lapsed" : "rate not found, so not counted";
      lines.push(line("solar", `Unused units, ${why}`, bank.wh, "Wh", null, 0, cite));
    }
  }
  if (scheme && bank.paise)
    lines.push(
      line("solar", "Unused credit, paid", bank.paise, "paise", null, -bank.paise, scheme.cite),
    );
  return lines;
}

/**
 * Consecutive months in order. The bank is settled after each March. Give one tariff for each
 * period if the months cross a change of tariff.
 */
export function year(
  months: Iterable<Readings>,
  home: Home,
  tariffs: Tariff | readonly Tariff[],
  choices: Choices = Choices(),
  bank: Bank = Bank(),
): YearBill {
  const known: readonly Tariff[] = "id" in tariffs ? [tariffs] : tariffs;
  const bills: Bill[] = [];
  const settlements: Line[] = [];
  for (const readings of months) {
    const before = bills.at(-1);
    if (before) {
      const due = next_month(before.month);
      if (readings.month !== due)
        throw new Error(`expected ${month_name(due)}, found ${month_name(readings.month)}`);
    }
    const fitting = known.filter((t) => applies_on(t, readings.month));
    if (fitting.length !== 1)
      throw new Error(`${fitting.length} tariffs cover ${month_name(readings.month)}, not one`);
    const made = bill(readings, home, fitting[0]!, bank, choices);
    bills.push(made);
    bank = made.bank;
    if (readings.month.slice(5, 7) === "03") {
      settlements.push(...settle(bank, home, fitting[0]!, choices));
      bank = Bank();
    }
  }
  const total = check(sum(bills.map((b) => b.total)) + charged(settlements));
  return { bills, settlements, bank, total };
}

function applies_on(tariff: Tariff, day: string): boolean {
  return tariff.valid_from <= day && day <= tariff.valid_to;
}

export function next_month(month: string): string {
  const year_number = Number(month.slice(0, 4));
  const month_number = Number(month.slice(5, 7));
  return month_number === 12
    ? date_of(year_number + 1, 1)
    : date_of(year_number, month_number + 1);
}

const MONTHS = [
  "January", "February", "March", "April", "May", "June",
  "July", "August", "September", "October", "November", "December",
];

function month_name(month: string): string {
  return `${MONTHS[Number(month.slice(5, 7)) - 1]} ${month.slice(0, 4)}`;
}
