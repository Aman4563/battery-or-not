// Whole numbers, exactly as Python works them out. A JavaScript number holds them exactly only up to
// 2^53, so a product that may pass it is worked out as a BigInt, and a result that would not fit is
// refused.

/** The value itself, if it is a whole number that is held exactly. */
export function check(value: number): number {
  if (!Number.isSafeInteger(value)) throw new RangeError("an amount is too large to stay exact");
  return value;
}

export function sum(values: readonly number[]): number {
  let total = 0;
  for (const value of values) total = check(total + value);
  return total;
}

/**
 * Up to here a quotient of two whole numbers, as JavaScript rounds it, stays on the right side of
 * every whole number. It would have to be nearer to one than 1 / bottom, and it never is.
 */
const NEAR = 2 ** 52;

/** Python's `a // b`: down, not towards zero. */
export function floor_div(top: number, bottom: number): number {
  if (bottom > 0 && bottom < NEAR && top < NEAR && top > -NEAR)
    return Math.floor(check(top) / check(bottom)) + 0;
  const rest = check(top) % check(bottom);
  const whole = (top - rest) / bottom;
  return rest !== 0 && rest < 0 !== bottom < 0 ? whole - 1 : whole;
}

export function ceil(top: number, bottom: number): number {
  return -floor_div(-top, bottom) || 0;
}

/** top / bottom to the nearest whole number, for a bottom above zero. Halves go away from zero. */
export function rounded(top: number, bottom: number): number {
  return rounded_of(top, 1, bottom);
}

function big_floor(top: bigint, bottom: bigint): bigint {
  const whole = top / bottom;
  return top % bottom !== 0n && top < 0n !== bottom < 0n ? whole - 1n : whole;
}

function product(a: number, b: number): [bigint] | number {
  const top = check(a) * check(b);
  return Number.isSafeInteger(top) ? top : [BigInt(a) * BigInt(b)];
}

/** a * b // bottom. */
export function floor_of(a: number, b: number, bottom: number): number {
  const top = product(a, b);
  if (typeof top === "number") return floor_div(top, bottom) || 0;
  return check(Number(big_floor(top[0], BigInt(check(bottom)))));
}

/** a * b / bottom, rounded up. */
export function ceil_of(a: number, b: number, bottom: number): number {
  return -floor_of(a, -b, bottom) || 0;
}

/** a * b / bottom to the nearest whole number. */
export function rounded_of(a: number, b: number, bottom: number): number {
  const top = check(a) * check(b);
  if (top < NEAR / 4 && top > -NEAR / 4 && check(bottom) < NEAR / 4) {
    const size = floor_div(2 * Math.abs(top) + bottom, 2 * bottom);
    return top < 0 ? -size || 0 : size;
  }
  const exact = BigInt(a) * BigInt(b);
  const low = BigInt(check(bottom));
  const size = (2n * (exact < 0n ? -exact : exact) + low) / (2n * low);
  return check(Number(exact < 0n ? -size : size));
}
