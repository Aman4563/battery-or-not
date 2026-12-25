// What a year costs one home, without a battery and with one, under every reading of its rules, as
// `yearly.py` works it out. `answer.ts` takes these costs and says whether a battery pays. The price
// of the battery is not in them, and neither is its wear.

import type { Contract, Option, Results } from "./answer.ts";
import {
  above_contract,
  fitting_contract,
  in_words,
  scheme_of,
  ways,
  year,
  type Choices,
  type Home,
} from "./bill.ts";
import { NO_BATTERY, type Battery, type HomeYear } from "./home.ts";
import { date_of, naive, parts, type Readings } from "./meter.ts";
import { check, sum } from "./num.ts";
import {
  CAR_LATER,
  CAR_TIMES,
  changed,
  DO_NOTHING,
  DRAWS,
  EXPORT_AT_PEAK,
  FILL_AND_EXPORT,
  FILL_WHEN_CHEAP,
  SAVE_FOR_PEAK,
  STORE_SUN,
  UNITS,
  WATCH_UNITS,
  type Rule,
  type Window,
} from "./rules.ts";
import { discharged_wh, missed_car_cost, months, simulate } from "./sim.ts";
import type { Tariff } from "./tariff.ts";

/** The hours that matter under one set of prices or solar rules. */
type Hours = {
  /** When the car may start, after the dear evening. */
  car_from: number | null;
  evening: Window;
  cheap: Window;
};

const [AT_ONCE, TEN, ELEVEN, MIDNIGHT] = CAR_TIMES as [null, number, number, number, number];

/** Kerala's prices by time of day. */
const KERALA: Hours = { car_from: TEN, evening: [18 * 60, 22 * 60], cheap: [6 * 60, 18 * 60] };
/** Kerala's 2025 solar rules, where the evening ends at 23:30. */
const KERALA_SOLAR: Hours = {
  car_from: MIDNIGHT,
  evening: [18 * 60, 24 * 60],
  cheap: [6 * 60, 18 * 60],
};
const BIHAR: Hours = { car_from: ELEVEN, evening: [17 * 60, 23 * 60], cheap: [9 * 60, 17 * 60] };
/** The evening and the night cost the same there, so nothing is gained by waiting for the night. */
const MAHARASHTRA: Hours = {
  car_from: AT_ONCE,
  evening: [17 * 60, 6 * 60],
  cheap: [9 * 60, 17 * 60],
};

const at = (rule: Rule, hours: Hours): Rule =>
  changed(rule, {
    car_from: hours.car_from,
    give: hours.evening,
    fill: rule.fill ? hours.cheap : null,
  });

/** Every run of an answer, in the order of `yearly.py`, which says how they were chosen. */
export const RUNS: readonly Rule[] = [
  // Without a battery: every way to move the car's charge that a run below has as well.
  DO_NOTHING,
  ...CAR_TIMES.slice(1).map((car_from) => changed(CAR_LATER, { car_from })),
  changed(CAR_LATER, { car_from: null, spread_car: true }),
  ...DRAWS.slice(1).map((draw_most_w) =>
    changed(CAR_LATER, { car_from: BIHAR.car_from, give: BIHAR.evening, draw_most_w }),
  ),
  // With one: spare sun, whatever the hour, with the car at each of its times.
  ...CAR_TIMES.slice(0, 4).map((car_from) => changed(STORE_SUN, { car_from })),
  changed(STORE_SUN, { spread_car: true }),
  // The hours of each tariff, with and without a fill from the grid and a sale in the evening.
  ...[KERALA, KERALA_SOLAR, BIHAR, MAHARASHTRA].flatMap((hours) =>
    [SAVE_FOR_PEAK, EXPORT_AT_PEAK, FILL_WHEN_CHEAP, FILL_AND_EXPORT].map((rule) =>
      at(rule, hours),
    ),
  ),
  // Bihar's night costs less than its evening and more than its day: serve until it is empty.
  changed(at(FILL_WHEN_CHEAP, BIHAR), { give: [BIHAR.evening[0], BIHAR.cheap[0]] }),
  // Bihar's charge on the highest draw of the month.
  ...[SAVE_FOR_PEAK, FILL_WHEN_CHEAP].flatMap((rule) =>
    DRAWS.slice(1).map((draw_most_w) => changed(at(rule, BIHAR), { draw_most_w })),
  ),
  // A fill that leaves room for the sun.
  ...[50, 25].map((fill_to_percent) =>
    changed(at(FILL_WHEN_CHEAP, KERALA_SOLAR), { fill_to_percent }),
  ),
  // Kerala's limit of 250 units a month, above which its prices by time of day begin.
  changed(at(FILL_WHEN_CHEAP, KERALA), { units: UNITS[0]! }),
  ...[KERALA, KERALA_SOLAR].map((hours) => changed(at(WATCH_UNITS, hours), { net_units: true })),
];

export const name_of = (rule: Rule): string =>
  rule.name === DO_NOTHING.name ? rule.name : `${rule.name}: ${rule.settings}`;

/** The part of a run that a bill needs. */
type Kept = { rule: Rule; months: Readings[]; missed_paise: number; discharged_wh: number };

/**
 * What every run costs from 1 April to 31 March, under each reading that `ways` gives. If a bigger
 * contract is cheaper for the home without a battery, every run is billed on it.
 */
export function yearly(
  home: Home,
  battery: Battery,
  tariff: Tariff,
  home_year: HomeYear,
  runs: readonly Rule[] = RUNS,
): Results[] {
  check_year(home_year);
  if (battery.capacity_wh <= 0 || battery.power_w <= 0)
    throw new Error("A battery needs a size and a power above zero.");
  const start = parts(home_year.start);
  const readings = ways(home, tariff, date_of(start.year, start.month));
  // Without a solar scheme nothing may be sent to the grid.
  const kept = runs
    .filter((rule) => home.scheme !== null || !rule.export)
    .map((rule): Kept => {
      const run = simulate(home_year, rule.battery ? battery : NO_BATTERY, home.solar_w, rule);
      return {
        rule,
        months: months(run, tariff),
        missed_paise: missed_car_cost(run.missed_car_wh),
        discharged_wh: discharged_wh(run),
      };
    });

  const alone = kept.filter((one) => !one.rule.battery);
  const contracts = contracts_of(readings, alone, tariff);
  return readings.map(([own, choices], n): Results => {
    const contract = contracts[n]!;
    const way = contract ? { ...own, contract_w: contract.taken_w } : own;
    const without: Record<string, Option> = {};
    const with_battery: Option[] = [];
    let missing: Results["missing"] = [];
    for (const one of kept) {
      const { bills, total } = year(one.months, way, tariff, choices);
      const option = {
        cost: check(total + one.missed_paise),
        billed_wh: sum(bills.map((bill) => bill.billed_wh)),
        discharged_wh: one.discharged_wh,
      };
      if (one.rule.battery) with_battery.push(option);
      else without[name_of(one.rule)] = option;
      // The same gaps in every month: they go by the home and the scheme.
      missing = bills[0]!.missing;
    }
    const scheme = scheme_of(way, tariff);
    return {
      reading: scheme ? `${scheme.id}: ${in_words(choices)}` : "no solar",
      without,
      battery: with_battery,
      missing,
      scheme: way.scheme,
      disputed: scheme?.status.state === "disputed",
      rules: scheme?.plain ?? null,
      left_out: scheme?.left_out ?? null,
      cuts: !home_year.grid.every(Boolean),
      contract,
    };
  });
}

/**
 * The smallest contract that ends the charge for demand above the home's own, for each reading. Null
 * for all of them if there is no such charge, or if the home is not cheaper on that contract.
 *
 * It goes by the cheapest of the runs `alone`, without a battery.
 */
function contracts_of(
  readings: readonly [Home, Choices][],
  alone: readonly Kept[],
  tariff: Tariff,
): (Contract | null)[] {
  const own = readings[0]![0];
  const charge = tariff.fixed;
  const stays = readings.map(() => null);
  if (charge.kind !== "by_demand") return stays;
  const cheapest = readings.map(([way, choices]) => {
    const totals = alone.map((one) => year(one.months, way, tariff, choices).total);
    const costs = totals.map((total, i) => total + alone[i]!.missed_paise);
    const at = costs.indexOf(Math.min(...costs));
    const one = alone[at]!;
    const peak_w = Math.max(...one.months.map((month) => month.peak_w));
    return { one, before: totals[at]!, peak_w };
  });
  const most = Math.max(...cheapest.map(({ peak_w }) => peak_w));
  const taken_w = fitting_contract(most, charge);
  const too_big = own.phase === "single_phase" && taken_w > charge.max_kw_single_phase * 1000;
  if (too_big || !above_contract(most, own.contract_w, charge)) return stays;
  const found = readings.map(([way, choices], n): Contract => {
    const { one, before, peak_w } = cheapest[n]!;
    const after = year(one.months, { ...way, contract_w: taken_w }, tariff, choices).total;
    const car_moved = one.rule.name !== DO_NOTHING.name;
    return { own_w: own.contract_w, taken_w, peak_w, before, after, car_moved };
  });
  return found.every(({ before, after }) => after < before) ? found : stays;
}

function check_year({ start, minutes, load }: HomeYear): void {
  const first = parts(start);
  const from_april = start === naive(first.year, 4, 1);
  if (!from_april || start + minutes * load.length !== naive(first.year + 1, 4, 1))
    throw new Error(
      "The home's year has to run from 1 April to 31 March, when solar units are settled.",
    );
}
