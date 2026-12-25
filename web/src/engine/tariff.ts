// Reading a tariff file. The files are those of the Python engine, which also checks them: every
// value's source, the order of the slabs and the hours of the day. Rates become whole numbers of
// ten-thousandths of a rupee, and times become minutes after midnight.

export const SCALE = 10_000;
export const DAY = 24 * 60;

export type Phase = "single_phase" | "three_phase";
export type Cite = { source: string; page: number | null; where: string };
export type Cites = readonly Cite[];
export type State = "in_force" | "disputed" | "unclear";
export type Status = { state: State };
export type Period = { start: number; end: number };
export type Zone = { id: string; periods: readonly Period[] };
export type Slab = { up_to: number | null; rate: number };

export type UnitPrices = { each_slab: readonly Slab[]; whole_period: readonly Slab[]; cite: Cites };

export type TimeOfDay = {
  kind: "percent" | "per_unit";
  percent: Record<string, number>;
  per_unit: Record<string, number>;
  phases: "any" | "three_phase";
  required: boolean;
  above_units: number | null;
  cite: Cites;
};

export type FixedByUnits = {
  kind: "by_units";
  rows: readonly { up_to: number | null; single_phase: number; three_phase: number }[];
  solar: { or_per_kw: number; cite: Cites } | null;
  cite: Cites;
};
export type FixedByPhase = {
  kind: "by_phase";
  single_phase: number;
  three_phase: number;
  per_10_kw_above_10_kw: number;
  urban: number;
  cite: Cites;
};
export type FixedByDemand = {
  kind: "by_demand";
  per_kw: number;
  least_percent_of_contract: number;
  excess_above_percent_of_contract: number;
  excess_multiplier: number;
  /** The largest load that a single-phase supply is given for. */
  max_kw_single_phase: number;
  cite: Cites;
};

export type PerUnit = { label: string; rate: number; only: "everyone" | "prepaid"; cite: Cites };
export type MeterRent = {
  label: string;
  single_phase: number;
  three_phase: number;
  only: "everyone" | "solar";
  cite: Cites;
};
export type Duty = { percent: number; on: "energy" | "energy_and_fixed"; cite: Cites };

export type YearEnd = {
  kind: "paid" | "lapses" | "unknown";
  rate: number | null;
  rate_for_earlier_homes: number | null;
  last: { rate: number; year: string; cite: Cites } | null;
  cite: Cites;
};

export type Scaled = {
  kind: "scaled";
  zones: readonly Zone[];
  into_bank: Record<string, number>;
  out_of_bank: Record<string, number>;
  use_order: readonly string[];
  unscaled_up_to_kw: number;
  surplus_pays_charges: boolean;
  monthly_charge_percent: number;
};
export type Netting = { kind: "any_hour" } | { kind: "same_zone"; rest_counts_as: string } | Scaled;

export type GridSupport = {
  units: "all_units_made" | "banked_units_used_outside_solar_hours";
  rates: readonly Slab[];
  above_kw: number;
  size_of: "plant" | "load";
  condition: string | null;
  until_then: { percent_of_exports: number; cite: Cites } | null;
  cite: Cites;
};

export type Limits = {
  starts: string;
  min_kw: number | null;
  max_kw: number | null;
  max_kw_single_phase: number | null;
  within_load: boolean;
  max_load_kw: number | null;
  earlier_plants_stay: boolean;
};

export type NetMetering = {
  kind: "net_metering";
  id: string;
  name: string;
  /** What an answer worked out on these rules says that it stands on. */
  plain: string | null;
  /** A way of these rules that isn't worked out, as a whole sentence for the answer. */
  left_out: string | null;
  status: Status;
  limits: Limits;
  netting: Netting;
  time_of_day: boolean;
  grid_support: GridSupport | null;
  year_end: YearEnd;
  cite: Cites;
};
export type NetBilling = {
  kind: "net_billing";
  id: string;
  name: string;
  plain: string | null;
  left_out: string | null;
  status: Status;
  limits: Limits;
  export_rate: number;
  peak: { start: number; end: number; percent: number; cite: Cites } | null;
  cite: Cites;
};
export type Scheme = NetMetering | NetBilling;

/** The most that an official text gives for a charge on each unit that keeps changing. */
export type Highest = {
  rate: number;
  /** The electricity duty on it, for each unit. Null where the tariff's duty isn't known. */
  duty: number | null;
  /** When it was charged, and to whom. */
  when: string;
  cite: Cites;
};

export type Missing = {
  item: string;
  /** The item in everyday words, for the sentence. Given if it could change an answer. */
  plain: string | null;
  about: "duty" | "year_end" | "subsidy" | "grid_support" | "other";
  could_change_answer: boolean;
  above_load_kw: number | null;
  /** For a charge on each unit. An answer is worked out without it and at this rate. */
  highest: Highest | null;
  /** The homes that the item is about, where it isn't every home. */
  only: "homes_without_solar" | null;
};

export type Tariff = {
  id: string;
  valid_from: string;
  valid_to: string;
  status: Status;
  zones: readonly Zone[];
  units: UnitPrices;
  time_of_day: TimeOfDay | null;
  per_unit: readonly PerUnit[];
  fixed: FixedByUnits | FixedByPhase | FixedByDemand;
  meter_rent: readonly MeterRent[];
  duty: Duty | null;
  solar: readonly Scheme[];
  missing: readonly Missing[];
};

/** What it adds to the price of a unit, as far as the duty is known. */
export const with_duty = (most: Highest): number => most.rate + (most.duty ?? 0);

/** A rate in rupees, such as "6.75" or "-0.85", in ten-thousandths of a rupee. */
export function parse_rate(value: unknown): number {
  const found = typeof value === "string" ? /^(-?)(\d+)(?:\.(\d{1,4}))?$/.exec(value) : null;
  if (!found) throw new Error('a rate is a string of rupees with at most four decimals, like "6.75"');
  const [, sign, whole, part = ""] = found;
  const amount = Number(whole) * SCALE + Number(part.padEnd(4, "0"));
  return sign ? -amount || 0 : amount;
}

/** A time of day such as "23:30", in minutes after midnight. "24:00" is the end of the day. */
export function parse_time(value: unknown): number {
  if (typeof value !== "string" || !/^(([01]\d|2[0-3]):[0-5]\d|24:00)$/.test(value))
    throw new Error('a time is a string like "06:00"');
  return Number(value.slice(0, 2)) * 60 + Number(value.slice(3));
}

// The parsed JSON has no types of its own.
type Raw = any;

const slabs = (given: Raw[]): Slab[] =>
  given.map((s) => ({ up_to: s.up_to, rate: parse_rate(s.rate) }));

const zones = (given: Raw[]): Zone[] =>
  given.map((z) => ({
    id: z.id,
    periods: z.periods.map((p: Raw) => ({ start: parse_time(p.start), end: parse_time(p.end) })),
  }));

const phases = (given: Raw): { single_phase: number; three_phase: number } => ({
  single_phase: parse_rate(given.single_phase),
  three_phase: parse_rate(given.three_phase),
});

function one_of<T extends string>(value: unknown, allowed: readonly T[]): T {
  if (!allowed.includes(value as T)) throw new Error(`unknown kind ${JSON.stringify(value)}`);
  return value as T;
}

function time_of_day(given: Raw): TimeOfDay | null {
  if (!given) return null;
  const per_unit = Object.entries(given.per_unit ?? {}).map(([zone, rate]) => [
    zone,
    parse_rate(rate),
  ]);
  return {
    kind: one_of(given.kind, ["percent", "per_unit"]),
    percent: given.percent ?? {},
    per_unit: Object.fromEntries(per_unit),
    phases: one_of(given.phases, ["any", "three_phase"]),
    required: given.required ?? false,
    above_units: given.above_units,
    cite: given.cite,
  };
}

function fixed(given: Raw): Tariff["fixed"] {
  const kind = one_of(given.kind, ["by_units", "by_phase", "by_demand"]);
  if (kind === "by_units") {
    const solar = given.solar
      ? { or_per_kw: parse_rate(given.solar.or_per_kw), cite: given.solar.cite }
      : null;
    const rows = given.rows.map((r: Raw) => ({ up_to: r.up_to, ...phases(r) }));
    return { kind, rows, solar, cite: given.cite };
  }
  if (kind === "by_phase")
    return {
      kind,
      ...phases(given),
      per_10_kw_above_10_kw: parse_rate(given.per_10_kw_above_10_kw),
      urban: parse_rate(given.urban),
      cite: given.cite,
    };
  return { ...given, kind, per_kw: parse_rate(given.per_kw) };
}

function netting(given: Raw): Netting {
  const kind = one_of(given.kind, ["any_hour", "same_zone", "scaled"]);
  return kind === "scaled" ? { ...given, zones: zones(given.zones) } : given;
}

function year_end(given: Raw): YearEnd {
  const rate = (value: unknown) => (value == null ? null : parse_rate(value));
  const last = given.last ? { ...given.last, rate: parse_rate(given.last.rate) } : null;
  return {
    kind: one_of(given.kind, ["paid", "lapses", "unknown"]),
    rate: rate(given.rate),
    rate_for_earlier_homes: rate(given.rate_for_earlier_homes),
    last,
    cite: given.cite,
  };
}

function grid_support(given: Raw): GridSupport | null {
  if (!given) return null;
  return {
    units: one_of(given.units, ["all_units_made", "banked_units_used_outside_solar_hours"]),
    rates: slabs(given.rates),
    above_kw: given.above_kw,
    size_of: one_of(given.size_of, ["plant", "load"]),
    condition: given.condition,
    until_then: given.until_then ?? null,
    cite: given.cite,
  };
}

function scheme(given: Raw): Scheme {
  const kind = one_of(given.kind, ["net_metering", "net_billing"]);
  const limits = { ...given.limits, earlier_plants_stay: given.limits.earlier_plants_stay ?? false };
  const said = { plain: given.plain ?? null, left_out: given.left_out ?? null };
  if (kind === "net_metering")
    return {
      ...given,
      ...said,
      limits,
      netting: netting(given.netting),
      grid_support: grid_support(given.grid_support),
      year_end: year_end(given.year_end),
    };
  const peak = given.peak
    ? { ...given.peak, start: parse_time(given.peak.start), end: parse_time(given.peak.end) }
    : null;
  return { ...given, ...said, limits, export_rate: parse_rate(given.export_rate), peak };
}

function highest(given: Raw): Highest | null {
  if (!given) return null;
  const duty = given.duty === null ? null : parse_rate(given.duty);
  return { ...given, rate: parse_rate(given.rate), duty };
}

/** A tariff from the parsed JSON of its file. */
export function parse_tariff(given: Raw): Tariff {
  return {
    id: given.id,
    valid_from: given.valid_from,
    valid_to: given.valid_to,
    status: given.status,
    zones: zones(given.zones),
    units: {
      each_slab: slabs(given.units.each_slab),
      whole_period: slabs(given.units.whole_period ?? []),
      cite: given.units.cite,
    },
    time_of_day: time_of_day(given.time_of_day),
    per_unit: given.per_unit.map((p: Raw) => ({
      ...p,
      rate: parse_rate(p.rate),
      only: p.only ?? "everyone",
    })),
    fixed: fixed(given.fixed),
    meter_rent: given.meter_rent.map((m: Raw) => ({
      ...m,
      ...phases(m),
      only: m.only ?? "everyone",
    })),
    duty: given.duty,
    solar: given.solar.map(scheme),
    missing: given.missing.map((m: Raw) => ({
      ...m,
      plain: m.plain ?? null,
      above_load_kw: m.above_load_kw ?? null,
      only: m.only ?? null,
      highest: highest(m.highest),
    })),
  };
}
