// Turn the yearly costs of every option into a sentence on whether a battery pays, as `answer.py`
// does: the same verdict, reasons and turning prices, and the same words.
//
// Costs and savings are whole paise before they are compared. The one fraction before that is what
// a rupee a year is worth today. It is worked out in the same steps as in Python, and both languages
// round each of those steps alike.

import { ceil, check, floor_div, rounded, rounded_of } from "./num.ts";
import { DO_NOTHING } from "./rules.ts";
import { parse_rate, SCALE, with_duty, type Highest, type Missing } from "./tariff.ts";

export type Verdict = "yes" | "no" | "depends";
export type Shape = "never" | "below" | "every";
export type Decider =
  | "surcharge"
  | "price"
  | "years"
  | "cycles"
  | "interest"
  | "reading"
  | "dispute"
  | "missing";

/** Wh times a rate, divided by this, is paise. */
const WH_RATE = 100_000;
/**
 * How large the margin has to be for an answer to stand while a rule is in dispute, or while the
 * bill leaves out an item whose size isn't known.
 */
const ENOUGH = 2;
/** The least that moving the car's charge has to save in a year, in paise, to be named. */
const CAR_NAMED = 50_000;
/** Rupees for each kWh. Outside these, an offer is not what a battery costs. */
const OFFER_PRICES = [2_000, 200_000] as const;
/** The longest warranty that is taken, and how far ahead a lifetime is looked for. */
const OFFER_YEARS = 25;
const BASIS_POINTS = 10_000;

export type Ends = readonly [number, number];

/** What a battery may cost and how long it may last, from the least to the most. */
export type Range = {
  /** Paise for each kWh of capacity, as sellers state it. All of it is taken as usable. */
  price: Ends;
  years: Ends;
  /** Full charges and discharges. */
  cycles: Ends;
  /** A year's interest in hundredths of a percent. */
  interest: Ends;
  /** Whether the longest life is our assumption, which no seller promises. */
  longest_assumed: boolean;
  /** Whether this is one offer that a visitor gave: one price and its warranty. */
  own: boolean;
  /** The size that a visitor's offer is for. */
  capacity_wh: number | null;
};

type Axes = Pick<Range, "price" | "years" | "cycles" | "interest">;

export function Range(given: Axes & Partial<Range>): Range {
  const range: Range = { longest_assumed: false, own: false, capacity_wh: null, ...given };
  const least = { price: 0, years: 1, cycles: 1, interest: 0 };
  for (const name of ["price", "years", "cycles", "interest"] as const) {
    const [low, high] = range[name];
    if (!(least[name] <= check(low) && low <= check(high)))
      throw new Error("each range runs from a least value up to a most value");
  }
  return range;
}

/** One battery offered at a price, with its size and warranty, in place of the range. */
export function offer(
  span: Range,
  rupees: number,
  kwh: string,
  years: number,
  cycles: number | null = null,
): Range {
  if (!Number.isSafeInteger(rupees)) throw new Error("The price of an offer is in whole rupees.");
  let watt_hours = 0;
  try {
    watt_hours = floor_div(parse_rate(kwh), 10);
  } catch {
    // Said below, as for a size of zero.
  }
  if (watt_hours <= 0)
    throw new Error('The size of an offer is in kWh above zero, written like "5.12".');
  const [low, high] = OFFER_PRICES;
  if (!(low * watt_hours <= rupees * 1000 && rupees * 1000 <= high * watt_hours))
    throw new Error("No home battery costs outside Rs 2,000 to Rs 2,00,000 for each kWh.");
  if (!Number.isInteger(years) || years < 1 || years > OFFER_YEARS)
    throw new Error(`A warranty is taken in whole years, from 1 to ${OFFER_YEARS} years.`);
  const price = rounded(rupees * 100 * 1000, watt_hours);
  return Range({
    ...span,
    price: [price, price],
    years: [years, years],
    cycles: cycles === null ? span.cycles : [cycles, cycles],
    longest_assumed: false,
    own: true,
    capacity_wh: watt_hours,
  });
}

/** One way to run the home for one year, with a battery or without one. */
export type Option = {
  /** The bills, and the car's missed energy at our price for it. No wear, and no battery price. */
  cost: number;
  /** The units on those bills, on which a fuel surcharge is charged. */
  billed_wh: number;
  /** What the battery gave. */
  discharged_wh: number;
};

/**
 * A contract for more demand, which costs the home less than its own does. It ends the charge for
 * what is drawn above the contract, and every option is billed on it.
 */
export type Contract = {
  own_w: number;
  taken_w: number;
  /** The year's highest draw of the home without a battery, run in its cheapest way. */
  peak_w: number;
  /** That home's bills of the year on its own contract, in paise. */
  before: number;
  /** The same on the contract that is taken. */
  after: number;
  /** Whether that way charges the car at another time than now. */
  car_moved: boolean;
};

/** Every option under one way to read the rules. */
export type Results = {
  reading: string;
  /** The options without a battery. Doing nothing and moving the car's charge are among them. */
  without: Readonly<Record<string, Option>>;
  /** Every run with a battery: every rule or planner, at every setting tried. */
  battery: readonly Option[];
  /** What the bill leaves out for this home. */
  missing: readonly Missing[];
  scheme: string | null;
  /** Whether sources disagree on whether the solar rules of this reading are in force. */
  disputed: boolean;
  /** What this reading stands on, in everyday words, where the sentence has to say it. */
  rules: string | null;
  /** A way of these rules that isn't worked out, as a whole sentence. */
  left_out: string | null;
  /**
   * Whether the year has power cuts. A battery then gives energy that is paid for and saves nothing
   * on the bill.
   */
  cuts: boolean;
  /** The contract that all of this is billed on, if it isn't the home's own. */
  contract: Contract | null;
};

/** Where the answer turns with the price, for a battery that lasts this many years. */
export type Turn = {
  years: number;
  /** As in Python: it pays at none of the prices, only below one, or it can pay at every one. */
  shape: Shape;
  /** Rupees for each kWh, rounded up to the next hundred. */
  rupees: number | null;
  /** That times the size, rounded up in the same way: the price of the whole battery. */
  whole_rupees: number | null;
};

/** A fraction in its lowest terms. */
export type Margin = { top: number; bottom: number };

export type Answer = {
  verdict: Verdict;
  /** What the costs say on their own, before anything unknown. */
  figures: Verdict;
  depends_on: Decider[];
  /**
   * For a "no", how many times as much the battery would have to save to pay. For a "yes", how many
   * times smaller the saving could be. Taken where the range and the surcharge are closest, while
   * the sentence tells it as billed.
   */
  margin: Margin | null;
  /** For the bill as it is, under the reading that is kindest to the battery. */
  turns: Turn[];
  /** The same at the highest surcharge. Empty if the sentence doesn't name the surcharge. */
  turns_at_highest: Turn[];
  /** All that the bill leaves out and could change the answer, for a page to list. */
  missing: string[];
  /** Those of them that the sentence names, because they could turn it. */
  named: string[];
  /** What to show beside "can pay", as whole sentences. Null where the battery doesn't pay. */
  hindsight: string | null;
  sentence: string;
};

const HINDSIGHT =
  "This is for the way to run the battery that turned out cheapest, picked once the year was " +
  "over. A battery in your home can't do that, so it can save less.";
const CUTS =
  "A battery can also carry you through power cuts while its charge lasts. We count what that " +
  "energy costs, and put no price on having light.";

/**
 * What the battery costs in one year, in whole paise: its price spread over its life as an annuity.
 * A full cycle is the capacity given out once.
 */
export function yearly_cost(
  price: number,
  capacity_wh: number,
  years: number,
  cycles: number,
  rate: number,
  discharged_wh = 0,
): number {
  const life = life_of(capacity_wh, years, cycles, discharged_wh);
  return each_year(price, capacity_wh, worth(rate, life));
}

function life_of(capacity_wh: number, years: number, cycles: number, discharged_wh: number): number {
  return discharged_wh ? Math.min(years, check(cycles * capacity_wh) / discharged_wh) : years;
}

function each_year(price: number, capacity_wh: number, value: number): number {
  return Math.floor(check(price * capacity_wh) / (1000 * value) + 0.5);
}

/**
 * What one rupee at the end of each year of a life is worth today. It only adds, multiplies and
 * divides, in a fixed order, since the powers of two languages can differ in the last digit.
 */
function worth(rate: number, years: number): number {
  if (!rate) return years;
  // The logarithm of 1 + interest, as a series.
  const step = rate / (2 * BASIS_POINTS + rate);
  let log = 0;
  let term = 2 * step;
  let n = 1;
  while (log + term / n > log) {
    log += term / n;
    term *= step * step;
    n += 2;
  }
  // What one rupee grows by over the life, as a series.
  const grown = years * log;
  let gain = 0;
  term = grown;
  n = 1;
  while (gain + term > gain) {
    gain += term;
    n += 1;
    term = (term * grown) / n;
  }
  return 1 / ((1 + 1 / gain) * (rate / BASIS_POINTS));
}

/** What a run saves in a year, in paise, and what the battery gave for it. */
type Saves = { paise: number; discharged_wh: number };
type Runs = readonly Saves[];
/** The runs of each reading, with one way to take the surcharge. */
type View = readonly Runs[];
/** A price, years, cycles and a rate. */
type Point = readonly [number, number, number, number];
/** `Math.max` or `Math.min`. */
type Choose = (...values: number[]) => number;
/** What the figures say at one surcharge, and where they turn. */
type Shown = readonly [Verdict, Turn[]];

/** Whether a battery pays: at a price and lifetime, one of its runs saves more than it costs. */
export function answer(
  results: readonly Results[],
  span: Range,
  capacity_wh: number,
  simulated: readonly string[] = [],
): Answer {
  const fuel = check_results(results, capacity_wh);
  const most = fuel?.highest ?? null;
  if (span.capacity_wh !== null && span.capacity_wh !== capacity_wh)
    throw new Error("the offer is for another size than the one that was run");

  const surcharges = most ? [0, with_duty(most)] : [0];
  const ends = surcharges.map((rate) => results.map((one) => saves(one, [rate], Math.max)));
  const kind = results.map((one) => saves(one, surcharges, Math.max));
  const unkind = results.map((one) => saves(one, surcharges, Math.min));
  const at_ends = ends.map((view) => figures_of(view, span, capacity_wh));
  let figures: Verdict = "depends";
  let margin: Margin | null = null;
  if (figures_of(kind, span, capacity_wh) === "no") {
    figures = "no";
    margin = short_by(kind, span, capacity_wh);
  } else if (figures_of(unkind, span, capacity_wh) === "yes") {
    figures = "yes";
    margin = spare(unkind, span, capacity_wh);
  }

  const gaps = results.flatMap((one) => one.missing.filter((gap) => gap.plain));
  const names = (listed: readonly Missing[]): string[] => [...new Set(listed.map((g) => g.plain!))];
  const missing = names(gaps);
  const unknown = names(gaps.filter((gap) => !gap.highest));
  // A rule in dispute needs a second set of rules beside it. A home on net billing has none.
  const disputed =
    results.some((one) => one.disputed) && new Set(results.map((one) => one.scheme)).size === 1;

  // What is said without a word on the surcharge has to hold for the bill as it is.
  let by_surcharge = false;
  let depends_on: Decider[] = [];
  let named: string[] = [];
  let shown: Shown[] = [["no", []]];
  let other: Turn[] = [];
  let near: (Margin | null)[] = [];
  if (figures === "depends") {
    shown = ends.map((view, i): Shown => [
      at_ends[i]!,
      span.own ? [] : turns_of(view, span, capacity_wh, Math.max),
    ]);
    // The ends disagree, or they agree and an option that is cheaper in between may turn it.
    by_surcharge = !same(shown[0], shown.at(-1)) || !at_ends.includes("depends");
    const told = ends.slice(0, by_surcharge ? 2 : 1);
    const found = new Set(
      told.flatMap((view, i) => (at_ends[i] === "depends" ? deciders(view, span, capacity_wh) : [])),
    );
    depends_on = DECIDERS.filter((name) => found.has(name));
    // There is no margin to keep here.
    named = unknown;
    if (found.has("reading") && !span.own)
      other = turns_of(ends[0]!, span, capacity_wh, Math.min);
  } else if (margin && !stands(margin) && (disputed || unknown.length)) {
    const measure = figures === "yes" ? spare : short_by;
    near = ends.map((view) => measure(view, span, capacity_wh));
    // If the bill as it is keeps the margin, only the surcharge brings the other answer close.
    by_surcharge = stands(near[0]!);
    const close = new Set([...unknown, ...(by_surcharge && fuel ? [fuel.plain] : [])]);
    named = missing.filter((name) => close.has(name));
    if (disputed) depends_on.push("dispute");
    if (named.length) depends_on.push("missing");
  }
  if (by_surcharge) depends_on.unshift("surcharge");
  const turns = shown[0]![1];

  const verdict: Verdict = depends_on.length ? "depends" : figures;
  const car = moving_the_car(results, surcharges);
  const lasts = span.own && figures === "no" ? [lasting(ends[0]!, span, capacity_wh)] : [];
  const rules = [...new Set(results.flatMap((one) => (one.rules ? [one.rules] : [])))];
  // Where the rules are named, a dispute about them is said there and not twice.
  const aside = disputed && !rules.length;
  const said: string[] = [];
  if (figures === "depends") {
    if (by_surcharge && most) {
      said.push(...with_and_without(span, capacity_wh, depends_on, most, shown));
    } else {
      said.push(...turning(span, capacity_wh, depends_on, turns, other));
    }
    if (aside) said.push("The solar rules used here are in dispute.");
    if (named.length)
      said.push(`${turns.length ? "Also not" : "Not"} in this bill: ${listed(named)}.`);
  } else if (verdict === "depends") {
    const what = depends_on.includes("dispute") ? ["on solar rules that are in dispute"] : [];
    if (named.length) what.push(`on what isn't in this bill: ${listed(named)}`);
    const here = how_close(span, figures, near[0]!, subject_of(span, capacity_wh));
    said.push(`It depends ${what.join(" and ")}. As billed here, ${here}`, ...lasts);
    if (by_surcharge && most) {
      const there = how_close(span, figures, near.at(-1)!, "it");
      said.push(`At a fuel surcharge of ${highest_of(most)} ${there}`);
    }
  } else {
    said.push(plain(span, capacity_wh, figures));
    if (aside) said.push("The solar rules used here are in dispute.");
    said.push(...lasts);
  }
  if (figures !== "no")
    said.push(
      span.own
        ? "That takes its price as the whole cost, and all of its stated size as usable."
        : "That leaves out installation and an inverter, and counts the whole stated size as usable.",
    );
  if (results[0]!.cuts) said.push(CUTS);
  said.push(...on_contract(results.flatMap((one) => one.contract ?? [])));
  if (car >= CAR_NAMED) {
    const rupees = grouped(floor_div(car, 10_000) * 100);
    said.push(
      `Charging the car at another time saves at least Rs ${rupees} a year, battery or not.`,
    );
  }
  if (rules.length) {
    const dispute = disputed ? ", which are in dispute" : "";
    said.push(`This is worked out under ${listed(rules)}${dispute}.`);
  }
  said.push(...new Set(results.flatMap((one) => (one.left_out ? [one.left_out] : []))));
  let sentence = said.join(" ");
  if (simulated.length)
    sentence = `With simulated ${simulated.join(" and ")}: ${sentence[0]!.toLowerCase()}${sentence.slice(1)}`;
  return {
    verdict,
    figures,
    depends_on,
    margin,
    turns,
    turns_at_highest: by_surcharge ? shown.at(-1)![1] : [],
    missing,
    named,
    hindsight: figures === "no" ? null : HINDSIGHT,
    sentence,
  };
}

/** Whether the figures keep their margin. Null means that nothing brings the other answer close. */
const stands = (margin: Margin | null): boolean =>
  margin === null || margin.top >= ENOUGH * margin.bottom;

/** Refuse what can't be compared, and give the surcharge that all of it is under. */
function check_results(results: readonly Results[], capacity_wh: number): Missing | null {
  if (!results.length) throw new Error("there are no results");
  if (check(capacity_wh) <= 0) throw new Error("a battery needs a capacity");
  const fuels = results.map((one) => one.missing.filter((gap) => gap.highest));
  const words = (fuel: readonly Missing[]): string =>
    JSON.stringify(fuel.map(({ highest: h }) => [h!.rate, h!.duty, h!.when, h!.cite]));
  const terms = ({ cuts, contract }: Results): string =>
    JSON.stringify([cuts, contract && [contract.own_w, contract.taken_w]]);
  const options = (one: Results): string => JSON.stringify(Object.keys(one.without).sort());
  results.forEach((one, i) => {
    if (options(one) !== options(results[0]!))
      throw new Error("every reading needs the same options");
    if (Object.keys(one.without).length < 2 || !(DO_NOTHING.name in one.without))
      throw new Error("a battery is compared with more than doing nothing");
    if (Object.values(one.without).some((option) => option.discharged_wh))
      throw new Error("an option without a battery can't have energy from one");
    if (!one.battery.length) throw new Error("no run with a battery");
    if (words(fuels[i]!) !== words(fuels[0]!) || fuels[i]!.length > 1)
      throw new Error("every reading needs the same highest rate, and only one");
    if (terms(one) !== terms(results[0]!))
      throw new Error("every reading needs the same power cuts and the same contract");
  });
  return fuels[0]![0] ?? null;
}

const cost_at = (option: Option, surcharge: number): number =>
  check(option.cost + rounded_of(option.billed_wh, surcharge, WH_RATE));

/**
 * What each run saves beside the cheapest option without a battery. Every run meets every option at
 * each surcharge, and `pick` takes one of those savings: max the end that is better for the battery,
 * min the one that is worse for it.
 */
function saves(one: Results, surcharges: readonly number[], pick: Choose): Runs {
  const costs = (option: Option): number[] => surcharges.map((rate) => cost_at(option, rate));
  const without = Object.values(one.without);
  const theirs = without.map(costs);
  // A battery may always stay idle. The home then costs what it costs without one.
  const found = [...one.battery, ...without].map((run) => {
    const own = costs(run);
    const each = theirs.map((them) => pick(...them.map((w, i) => check(w - own[i]!))));
    return { paise: Math.min(...each), discharged_wh: check(run.discharged_wh) };
  });
  return unbeaten(found);
}

/**
 * The runs that can matter. One that saves no more than another and gives out no less wears the
 * battery no less, so it is never the kindest.
 */
function unbeaten(runs: Saves[]): Runs {
  const kept: Saves[] = [];
  for (const run of runs.sort((a, b) => b.paise - a.paise || a.discharged_wh - b.discharged_wh))
    if (!kept.length || run.discharged_wh < kept.at(-1)!.discharged_wh) kept.push(run);
  return kept;
}

function run_cost(run: Saves, capacity_wh: number, point: Point): number {
  const [price, years, cycles, rate] = point;
  return yearly_cost(price, capacity_wh, years, cycles, rate, run.discharged_wh);
}

/** A tie does not pay, but a battery that costs nothing need not save anything. */
function pays(runs: Runs, capacity_wh: number, point: Point): boolean {
  return runs.some((run) => {
    const cost = run_cost(run, capacity_wh, point);
    return cost < run.paise || (cost === 0 && run.paise === 0);
  });
}

/** The point that is kindest to a battery, and the least kind one. */
function corners({ price, years, cycles, interest }: Range): [Point, Point] {
  return [
    [price[0], years[1], cycles[1], interest[0]],
    [price[1], years[0], cycles[0], interest[1]],
  ];
}

/**
 * A higher price or rate only raises the cost, and more years or cycles only lower it. So two
 * corners of the ranges show everything that can happen inside them.
 */
function figures_of(view: View, span: Range, capacity_wh: number): Verdict {
  const [kindest, hardest] = corners(span);
  if (view.every((runs) => pays(runs, capacity_wh, hardest))) return "yes";
  return view.some((runs) => pays(runs, capacity_wh, kindest)) ? "depends" : "no";
}

function reduced(top: number, bottom: number): Margin {
  let [a, b] = [top, bottom];
  while (b) [a, b] = [b, a % b];
  return { top: top / a, bottom: bottom / a };
}

const less = (a: Margin, b: Margin): boolean =>
  BigInt(a.top) * BigInt(b.bottom) < BigInt(b.top) * BigInt(a.bottom);
const smaller = (a: Margin, b: Margin): Margin => (less(b, a) ? b : a);
const larger = (a: Margin, b: Margin): Margin => (less(a, b) ? b : a);

/** How many times as much the closest run would have to save. Null if nothing saves at all. */
function short_by(view: View, span: Range, capacity_wh: number): Margin | null {
  const [kindest] = corners(span);
  const each = view.flatMap((runs) =>
    runs
      .filter((run) => run.paise > 0)
      .map((run) => reduced(run_cost(run, capacity_wh, kindest), run.paise)),
  );
  return each.length ? each.reduce(smaller) : null;
}

/**
 * How many times smaller the saving could be under every reading. Null if it could be zero, because
 * the battery costs nothing.
 */
function spare(view: View, span: Range, capacity_wh: number): Margin | null {
  const [, hardest] = corners(span);
  const ratios: Margin[] = [];
  for (const runs of view) {
    const each = runs
      .filter((run) => run.paise >= 0)
      .map((run) => [run.paise, run_cost(run, capacity_wh, hardest)] as const);
    if (each.every(([, cost]) => cost))
      ratios.push(each.map(([saving, cost]) => reduced(saving, cost)).reduce(larger));
  }
  return ratios.length ? ratios.reduce(smaller) : null;
}

/** What moving the car's charge saves at least, in paise, whatever the surcharge and reading. */
function moving_the_car(results: readonly Results[], surcharges: readonly number[]): number {
  const each = results.map((one) => {
    const nothing = one.without[DO_NOTHING.name]!;
    return Math.max(
      ...Object.values(one.without).map((option) =>
        Math.min(...surcharges.map((rate) => cost_at(nothing, rate) - cost_at(option, rate))),
      ),
    );
  });
  return Math.min(...each);
}

type Worth = (rate: number, years: number) => number;

/** `worth`, which remembers what it was asked. */
function remembered(): Worth {
  const known = new Map<number, Map<number, number>>();
  return (rate, years) => {
    let lives = known.get(rate);
    if (!lives) known.set(rate, (lives = new Map()));
    let found = lives.get(years);
    if (found === undefined) lives.set(years, (found = worth(rate, years)));
    return found;
  };
}

/**
 * The lowest price for each kWh, in whole paise, at which no run pays. One more than the highest
 * price looked at stands for all that is above it.
 */
function cut(
  runs: Runs,
  span: Range,
  capacity_wh: number,
  years: number,
  cycles: number,
  rate: number,
  worth_of: Worth = worth,
): number {
  const top = span.price[1] + 1;
  let found = 0;
  for (const run of runs) {
    if (run.paise < 0) continue;
    // A run pays while it costs less than this in a year.
    const limit = Math.max(run.paise, 1);
    const value = worth_of(rate, life_of(capacity_wh, years, cycles, run.discharged_wh));
    let price = Math.min(Math.ceil(((limit - 0.5) * (1000 * value)) / capacity_wh), top);
    // The cost is rounded, so the price that follows from it can be off by a little.
    while (price < top && each_year(price, capacity_wh, value) < limit) price += 1;
    while (price && each_year(price - 1, capacity_wh, value) >= limit) price -= 1;
    found = Math.max(found, price);
  }
  return found;
}

const DECIDERS = ["price", "years", "cycles", "interest", "reading"] as const;

const by_size = (values: Iterable<number>): number[] => [...new Set(values)].sort((a, b) => a - b);

/**
 * What can by itself turn "pays" into "does not pay" somewhere inside the ranges.
 *
 * At each whole year, and for each reading, the battery pays at the prices below one value. That
 * value is cut to the prices looked at: the lowest means none of them, one more than the highest
 * means all. Two things differ only if their cut values do.
 */
function deciders(view: View, span: Range, capacity_wh: number): Decider[] {
  const [low, high] = span.price;
  const [youngest, oldest] = span.years;
  const years = Array.from({ length: oldest - youngest + 1 }, (_, i) => youngest + i);
  const [fewest, most] = span.cycles;
  // Where the rated cycles stop or start to end a run's life, and both sides of that.
  const used_up = new Set([fewest, most]);
  for (const year of years)
    for (const runs of view)
      for (const run of runs) {
        const at = floor_div(year * run.discharged_wh, capacity_wh);
        for (const cycle of [at, at + 1]) if (fewest < cycle && cycle < most) used_up.add(cycle);
      }
  const cycles = by_size(used_up);
  const [least, top] = span.interest;
  const rates = by_size([0, 1, 2, 3, 4].map((step) => least + floor_div((top - least) * step, 4)));

  const worth_of = remembered();
  const known = view.map(() => years.map(() => new Map<number, number>()));
  const cut_of = (n: number, year: number, cycle: number, rate: number): number => {
    const seen = known[n]![year - youngest]!;
    const key = check(cycle * (top + 1) + rate);
    let found = seen.get(key);
    if (found === undefined) {
      found = Math.max(cut(view[n]!, span, capacity_wh, year, cycle, rate, worth_of), low);
      seen.set(key, found);
    }
    return found;
  };

  type Key = [number, number, number];
  const axes = [span.years, span.cycles, span.interest] as const;
  const at_key = (n: number, key: Key): number => cut_of(n, key[0], key[1], key[2]);

  /**
   * Both sides of each place along the axis where this reading starts or stops paying at one end of
   * the prices. The key is held but for that axis.
   */
  function turning_places(n: number, held: Key, axis: number): number[] {
    const [first, last] = axes[axis]!;
    const key: Key = [...held];
    const at = (moved: number): number => {
      key[axis] = moved;
      return at_key(n, key);
    };
    const found: number[] = [];
    for (const limit of [low, high]) {
      const start = at(first) > limit;
      if (start === at(last) > limit) continue;
      let [below, above] = [first, last];
      while (above - below > 1) {
        const middle = Math.floor((below + above) / 2);
        if (at(middle) > limit === start) below = middle;
        else above = middle;
      }
      found.push(below, above);
    }
    return found;
  }

  /** Points of each reading, at each whole year, on both sides of where it turns. */
  const places: { n: number; key: Key }[] = [];
  for (let n = 0; n < view.length; n += 1)
    for (const year of years)
      for (const [axis, other] of [
        [2, 1],
        [1, 2],
      ] as const)
        for (const held of axes[other]) {
          const key: Key = [year, 0, 0];
          key[other] = held;
          for (const place of turning_places(n, key, axis)) {
            const there: Key = [...key];
            there[axis] = place;
            places.push({ n, key: there });
          }
        }

  /** Whether the readings differ somewhere between the steps of the table. */
  const between_readings = (): boolean =>
    places.some(({ key }) => new Set(view.map((_, m) => at_key(m, key))).size > 1);

  /**
   * Whether the axis decides between the steps of the table. A price turns from paying to not paying
   * at some rate or cycle count; look on both sides of each such place.
   */
  function narrow(axis: number, n: number): boolean {
    const [fixed, held] = axis === 0 ? [cycles, 1] : [years, 0];
    const moving = axis === 2 ? 1 : 2;
    for (const value of fixed)
      for (const end of axes[axis]!) {
        const key: Key = [0, 0, 0];
        key[held] = value;
        key[axis] = end;
        for (const place of turning_places(n, key, moving)) {
          key[moving] = place;
          const pair = axes[axis]!.map((side) => {
            const there: Key = [...key];
            there[axis] = side;
            return at_key(n, there);
          });
          if (pair[0] !== pair[1]) return true;
        }
      }
    return false;
  }

  // Every reading, year, cycle count and rate, one after the other.
  const sizes = [view.length, years.length, cycles.length, rates.length];
  const table: number[] = [];
  for (let n = 0; n < view.length; n += 1)
    for (const year of years)
      for (const cycle of cycles) for (const rate of rates) table.push(cut_of(n, year, cycle, rate));

  /** Whether the table changes along one of its four axes. */
  function differs(axis: number): boolean {
    const stride = sizes.slice(axis + 1).reduce((a, b) => a * b, 1);
    return table.some((value, i) => {
      const along = Math.floor(i / stride) % sizes[axis]!;
      return value !== table[i - along * stride];
    });
  }

  const inside = (value: number): boolean => low < value && value <= high;
  const found: Decider[] = [];
  if (table.some(inside) || places.some(({ n, key }) => inside(at_key(n, key))))
    found.push("price");
  (["years", "cycles", "interest"] as const).forEach((name, axis) => {
    if (differs(axis + 1) || view.some((_, n) => narrow(axis, n))) found.push(name);
  });
  if (differs(0) || between_readings()) found.push("reading");
  return found;
}

/**
 * At both ends of the lifetime, the price below which a battery can pay: for the kindest reading
 * where `pick` is max, and for the least kind where it is min.
 */
function turns_of(view: View, span: Range, capacity_wh: number, pick: Choose): Turn[] {
  const [low, high] = span.price;
  return [...new Set(span.years)].map((years): Turn => {
    const at = (runs: Runs): number =>
      cut(runs, span, capacity_wh, years, span.cycles[1], span.interest[0]);
    const price = pick(...view.map(at));
    if (price <= low) return { years, shape: "never", rupees: null, whole_rupees: null };
    if (price > high) return { years, shape: "every", rupees: null, whole_rupees: null };
    const rupees = ceil(price, 10_000) * 100;
    const whole_rupees = ceil(rupees * capacity_wh, 100_000) * 100;
    return { years, shape: "below", rupees, whole_rupees };
  });
}

/**
 * How long a visitor's offer would have to last to pay, counting its most rated charges. The charges
 * can end a battery's life before its years do. Then no length of life helps.
 */
function lasting(view: View, span: Range, capacity_wh: number): string {
  const [fewest, most] = span.cycles;
  const first = (rate: number, charges_run_out: boolean): number | null => {
    const runs_of = (runs: Runs): Runs =>
      charges_run_out ? runs : runs.map((run) => ({ ...run, discharged_wh: 0 }));
    for (let years = span.years[0] + 1; years <= OFFER_YEARS; years += 1)
      if (view.some((runs) => pays(runs_of(runs), capacity_wh, [span.price[0], years, most, rate])))
        return years;
    return null;
  };
  const [least, top] = span.interest;
  const without = first(least, true);
  const with_loan = first(top, true);
  const whose = fewest < most ? ", the most that sellers claim," : "";
  const spent = `its ${grouped(most)} charges${whose} would be used up`;
  if (without === null) {
    if (first(least, false) === null)
      return `It would not pay even if it lasted ${OFFER_YEARS} years.`;
    return `${start(spent)} before it paid for itself.`;
  }
  if (!top) return `It would have to last ${years_of(without)}.`;
  const loan = `with a loan at ${percent(top)}`;
  if (with_loan === null) {
    const rest =
      first(top, false) === null ? `it would not pay even in ${OFFER_YEARS}.` : `${spent} first.`;
    return `It would have to last ${years_of(without)} without interest; ${loan} ${rest}`;
  }
  return `It would have to last ${years_of(without)} without interest, or ${with_loan} ${loan}.`;
}

// Words.

const start = (words: string): string => words[0]!.toUpperCase() + words.slice(1);

/** A whole number with commas as in India: 1,20,000. */
const grouped = (value: number): string => String(value).replace(/\B(?=(\d\d)*\d{3}$)/g, ",");

/** A whole number of hundredths or thousandths, as a decimal without zeros at its end. */
function decimal(value: number, places: number): string {
  const digits = String(value).padStart(places + 1, "0");
  const part = digits.slice(-places).replace(/0+$/, "");
  return digits.slice(0, -places) + (part && `.${part}`);
}

/** A rate as printed: at least two decimals, and more only if they matter. */
function rupees_of(rate: number): string {
  const part = String(rate % SCALE).padStart(4, "0").replace(/0{1,2}$/, "");
  return `${Math.floor(rate / SCALE)}.${part}`;
}

const size_of = (capacity_wh: number): string => `${decimal(capacity_wh, 3)} kWh`;
const percent = (rate: number): string => `${decimal(rate, 2)}%`;
const years_of = (years: number): string => `${years} year${years > 1 ? "s" : ""}`;

function a_battery(capacity_wh: number): string {
  const whole = String(Math.floor(capacity_wh / 1000));
  const article = whole.startsWith("8") || whole === "11" || whole === "18" ? "an" : "a";
  return `${article} ${size_of(capacity_wh)} battery`;
}

const subject_of = (span: Range, capacity_wh: number): string =>
  span.own ? `this ${size_of(capacity_wh)} offer` : a_battery(capacity_wh);

function loan_of(span: Range): string {
  const top = span.interest[1];
  return top ? `, also with a loan at up to ${percent(top)}` : "";
}

/** A yes or a no that stands. */
function plain(span: Range, capacity_wh: number, figures: Verdict): string {
  const yes = figures === "yes";
  const subject = subject_of(span, capacity_wh);
  let said = start(there(span, figures, [], subject));
  if (span.own) {
    const pays = yes ? `can pay for itself here${loan_of(span)}` : "doesn't pay for itself here";
    said = `Over the ${years_of(span.years[0])} of its warranty, ${subject} ${pays}.`;
  }
  return `${yes ? "Yes" : "No"}. ${said}`;
}

/** What holds at one surcharge. */
function there(span: Range, figures: Verdict, turns: readonly Turn[], subject: string): string {
  if (span.own) {
    const pays = figures === "no" ? "doesn't pay" : "can pay";
    const tail = { yes: loan_of(span), no: "", depends: ", but not in every case" }[figures];
    return `${subject} ${pays} for itself here over the ${years_of(span.years[0])} of its warranty${tail}.`;
  }
  if (figures === "yes")
    return `${subject} can pay for itself here, at every price and lifetime we looked at${loan_of(span)}.`;
  if (figures === "no")
    return `${subject} doesn't pay for itself here, even at the lowest price and longest life we looked at.`;
  if (turns.every((turn) => turn.shape === "every"))
    return `${subject} can pay here at every price and lifetime we looked at, but not in every case.`;
  return clauses(turns, span.longest_assumed ? span.years[1] : null, subject);
}

const highest_of = (most: Highest): string =>
  `Rs ${rupees_of(most.rate)} a unit, the highest that we found in an official text,`;

/** What holds without the surcharge, and what at the highest one. */
function with_and_without(
  span: Range,
  capacity_wh: number,
  depends_on: readonly Decider[],
  most: Highest,
  shown: readonly Shown[],
): string[] {
  const said = ["It depends on the fuel surcharge, which changes from month to month."];
  const subject = subject_of(span, capacity_wh);
  const at_most = `at ${highest_of(most)}`;
  const [first, before] = shown[0]!;
  const [last, after] = shown[1]!;
  if (same(shown[0], shown[1])) {
    said.push(`Without it and ${at_most} ${there(span, first, before, subject)}`);
    said.push(first === "no" ? "In between it may." : "In between it may not.");
    return said;
  }
  said.push(`Without it, ${there(span, first, before, subject)}`);
  said.push(`${start(at_most)} ${there(span, last, after, "it")}`);
  const others = others_of(depends_on);
  if (others.length) said.push(`It also depends ${listed(others)}.`);
  const priced = [...before, ...after].some((turn) => turn.shape === "below");
  if (depends_on.includes("reading") && priced && !span.own)
    said.push(`The prices above are for ${MOST_KIND}.`);
  return said;
}

/** How near the figures are to the other answer, at one surcharge. */
function how_close(span: Range, figures: Verdict, margin: Margin | null, subject: string): string {
  const over = span.own ? ` over the ${years_of(span.years[0])} of its warranty` : "";
  if (figures === "yes") {
    if (!margin) return `${subject} can pay${over}, whatever it saves.`;
    // The smallest whole percent less at which it no longer pays.
    const under = ceil(100 * (margin.top - margin.bottom), margin.top);
    return `${subject} can pay${over}, but not if it saved ${under}% less.`;
  }
  if (!margin) return `${subject} saves nothing.`;
  const { top, bottom } = margin;
  const more =
    check(10 * top) >= check(11 * bottom) ? `more than ${times(margin)} as much` : "a little more";
  const it = span.own ? "the battery" : "it";
  const would = stands(margin) ? `and ${it} would have` : `but ${it} would only have`;
  return `${subject} doesn't pay${over}, ${would} to save ${more}.`;
}

/** Rounded down, so that "more than" stays true. */
function times({ top, bottom }: Margin): string {
  if (top >= check(10 * bottom)) return "10 times";
  const tenths = floor_div(top * 10, bottom);
  const tenth = tenths % 10;
  return `${Math.floor(tenths / 10)}${tenth ? `.${tenth}` : ""} times`;
}

const MOST_KIND = "the reading that helps a battery most";
const LEAST_KIND = "the reading that helps a battery least";

/** What an answer depends on beside the surcharge, the price and the years. */
function others_of(depends_on: readonly Decider[]): string[] {
  const words = [
    ["cycles", "on how many charges it is good for"],
    ["interest", "on the interest rate"],
    ["reading", "on how the solar rules are read"],
  ] as const;
  return words.flatMap(([name, said]) => (depends_on.includes(name) ? [said] : []));
}

const same = (a: unknown, b: unknown): boolean => JSON.stringify(a) === JSON.stringify(b);

function turning(
  span: Range,
  capacity_wh: number,
  depends_on: readonly Decider[],
  turns: readonly Turn[],
  other: readonly Turn[],
): string[] {
  const others = others_of(depends_on);
  if (span.own)
    return [
      `Whether ${subject_of(span, capacity_wh)} pays over the ${years_of(span.years[0])} of its ` +
        `warranty depends ${listed(others)}.`,
    ];
  const battery = start(a_battery(capacity_wh));
  const differ = other.length > 0 && !same(other, turns);
  if (turns.every((turn) => turn.shape === "every")) {
    const said = [
      `It depends ${listed(others)}. ${battery} can pay here at every price and lifetime we looked ` +
        "at, but not in every case.",
    ];
    if (differ) said.push(`Under ${LEAST_KIND}, ${clauses(other, null, "it")}`);
    return said;
  }
  const said = ["It depends.", clauses(turns, span.longest_assumed ? span.years[1] : null, battery)];
  if (others.length) {
    const also = `It also depends ${listed(others)}.`;
    said.push(
      differ
        ? `${also} The prices above are for ${MOST_KIND}. Under the one that helps it least, ` +
            clauses(other, null, "it")
        : also,
    );
  }
  return said;
}

/** The first clause names its subject. The second goes on from it. */
function clauses(turns: readonly Turn[], assumed: number | null, subject: string): string {
  if (subject === "it" && turns.every((turn) => turn.shape === "never"))
    return "it pays at none of those prices.";
  const said: string[] = [];
  let priced = false;
  turns.forEach((turn, index) => {
    let lasts = `if it lasts ${index ? turn.years : years_of(turn.years)}`;
    if (turn.years === assumed) lasts += ", which no seller promises";
    const before = index ? turns[0]!.shape : null;
    const who = index ? "" : `${subject} `;
    if (turn.shape === "below") {
      const each = `Rs ${grouped(turn.rupees!)} per kWh${priced ? "" : " of its size"}`;
      priced = true;
      const only = before === "below" ? "" : index ? "only " : "pays only ";
      said.push(`${who}${only}below Rs ${grouped(turn.whole_rupees!)} (${each}) ${lasts}`);
    } else if (turn.shape === "every") {
      said.push(`${who}can pay at every price we looked at ${lasts}`);
    } else if (before === "never") {
      said.push(`at none ${lasts}`);
    } else {
      said.push(`${who}pays at none of the prices we looked at ${lasts}`);
    }
  });
  return `${said.join(", and ")}.`;
}

/** What the contract that fits saves without a battery. */
function on_contract(found: readonly Contract[]): string[] {
  if (!found.length) return [];
  const before = found.map((one) => rounded(one.before, 100));
  const after = found.map((one) => rounded(one.after, 100));
  const saves = new Set(before.map((old, i) => old - after[i]!));
  const pay = (rupees: readonly number[]): string =>
    `Rs ${[...new Set([Math.min(...rupees), Math.max(...rupees)])].map(grouped).join(" to ")}`;
  const { own_w, taken_w } = found[0]!;
  const most = found.reduce((a, b) => (b.peak_w > a.peak_w ? b : a));
  const draw = decimal(ceil(most.peak_w, 100), 1);
  const car = most.car_moved ? ", even if the car is charged at another time" : "";
  const least = saves.size > 1 ? "at least " : "";
  return [
    `Your contract is for ${decimal(own_w, 3)} kW and you use up to ${draw}${car}. One for ` +
      `${decimal(taken_w, 3)} kW ends the double charge and saves ${least}Rs ` +
      `${grouped(Math.min(...saves))} a year: without a battery you would pay ${pay(after)} and ` +
      `not ${pay(before)}. We compared the battery on that contract.`,
  ];
}

function listed(words: readonly string[]): string {
  if (words.length < 2) return words.join("");
  return `${words.slice(0, -1).join(", ")} and ${words.at(-1)}`;
}
