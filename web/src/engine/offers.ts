// What sellers ask for a home battery, and the range of price and life that follows from it, as
// `offers.py` reads them. The file is the one that Python reads, which also checks it: every offer's
// link and date, and the kind of each value.

import { Range } from "./answer.ts";
import { check, floor_div, rounded } from "./num.ts";
import { parse_rate } from "./tariff.ts";

/** Full cycles that a page claims, and the depth of discharge that it claims them at. */
export type Claim = {
  claimed: number;
  /** Null where the page names no depth. The claim is then taken at full depth. */
  depth_percent: number | null;
};

export type Offer = {
  seller: string;
  model: string;
  link: string;
  read_on: string;
  /** Nominal capacity. No seller states the usable capacity. */
  kwh: string;
  kwh_basis: string;
  /** Rupees, as shown. */
  price: string;
  gst: "included" | "excluded" | "not stated";
  price_words: string;
  warranty_years: number | null;
  warranty_words: string;
  /** Another length that the same page sells. */
  other_warranty?: string;
  /** No seller warrants them. */
  cycles: readonly Claim[];
  cycle_words: string | null;
  marketplace: boolean;
};

export type Offers = {
  title: string;
  note: string;
  gst_percent: number;
  marketplace_reason: string;
  longest_years: { years: number; reason: string };
  highest_interest: { percent: string; what: string; link: string; read_on: string };
  offers: readonly Offer[];
};

/** Each claim as cycles of the whole capacity: the cycles times their depth. */
export const full_cycles = (offer: Offer): number[] =>
  offer.cycles.map((c) => floor_div(check(c.claimed * (c.depth_percent ?? 100)), 100));

/** Paise for each nominal kWh, to the nearest rupee. */
const to_rupee = (offer: Offer): number =>
  rounded(parse_rate(offer.price), parse_rate(offer.kwh)) * 100;

/** A number with at most two decimals, in hundredths. */
function in_hundredths(value: string): number {
  const rate = parse_rate(value);
  if (rate % 100) throw new Error(`${value} has more than two decimals`);
  return rate / 100;
}

/** Prices are those that include tax. Years and cycles leave out marketplace listings. */
export function range_of(found: Offers): Range {
  const taxed = found.offers.filter((offer) => offer.gst === "included").map(to_rupee);
  const own = found.offers.filter((offer) => !offer.marketplace);
  const warranties = own.flatMap((offer) => offer.warranty_years ?? []);
  const cycles = own.flatMap(full_cycles);
  return Range({
    price: [Math.min(...taxed), Math.max(...taxed)],
    years: [Math.min(...warranties), found.longest_years.years],
    cycles: [Math.min(...cycles), Math.max(...cycles)],
    interest: [0, in_hundredths(found.highest_interest.percent)],
    longest_assumed: true,
  });
}

/** The offers from the parsed JSON of their file. */
export function read_offers(given: Offers): Offers {
  in_hundredths(given.highest_interest.percent);
  if (given.offers.some((offer) => parse_rate(offer.kwh) <= 0))
    throw new Error("an offer needs a capacity");
  return given;
}
