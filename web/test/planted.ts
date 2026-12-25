// One planted difference, in the first home that arrives. Python's workers are then busy with the next
// ones. `ends.test.ts` runs this file and expects it to fail. Its name does not end in `.test.ts`, so
// that `npm test` leaves it out.

import assert from "node:assert/strict";
import { test } from "node:test";

import { cases, differs } from "./python.ts";

test("a planted difference", async () => {
  const started = (group: number): void => console.log(`group ${group}`);
  for await (const one of cases("yearly_cases.py", started)) {
    const ours = one.kind === "home" ? { planted: true } : one.expect;
    assert.equal(differs(ours, one.expect), null, "the planted difference was found");
  }
});
