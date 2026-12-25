// Shared cases: Python pipes them, one JSON object a line. Nothing is stored, and a failure names
// the case and the field, never an amount.

import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { createInterface } from "node:readline";
import { fileURLToPath } from "node:url";

import type { Answer } from "../src/engine/answer.ts";
import { ROOT } from "./files.ts";

/** Where two values first differ, or null. It says where, never what. */
export function differs(ours: unknown, theirs: unknown, at = ""): string | null {
  if (ours === theirs) return null;
  if (typeof ours !== "object" || typeof theirs !== "object" || !ours || !theirs) return at || "it";
  const names = new Set([...Object.keys(ours), ...Object.keys(theirs)]);
  if (Array.isArray(ours) !== Array.isArray(theirs)) return at || "it";
  for (const name of names) {
    const found = differs((ours as any)[name], (theirs as any)[name], `${at}.${name}`);
    if (found) return found;
  }
  return null;
}

/** What the work gives, or the words with which it refuses. */
export function outcome(work: () => unknown): unknown {
  try {
    return work();
  } catch (error) {
    if (error instanceof RangeError) throw error;
    return { refused: (error as Error).message };
  }
}

/** An answer with its margin as Python writes it. */
export const shown = (found: Answer): unknown => ({
  ...found,
  margin: found.margin && [found.margin.top, found.margin.bottom],
});

/** End a whole group of processes, if any of them is left. */
function stop(group: number): void {
  try {
    process.kill(-group, "SIGKILL");
  } catch {
    // All of them have ended.
  }
}

/** Every case that a script of this repository writes. `started` is told its group of processes. */
export async function* cases(
  script: string,
  started: (group: number) => void = () => {},
): AsyncGenerator<any> {
  // `uv` starts Python, and Python its workers. Each of them holds the pipe open, and one that can't
  // write to it any more waits for good. So a check that stops early has to end them all.
  const python = spawn("uv", ["run", "--locked", "python", `scripts/${script}`], {
    cwd: fileURLToPath(ROOT),
    stdio: ["ignore", "pipe", "inherit"],
    detached: true,
  });
  if (python.pid) started(python.pid);
  const ended = new Promise<number | null>((done) => python.on("close", done));
  let whole = false;
  try {
    for await (const text of createInterface({ input: python.stdout, crlfDelay: Infinity }))
      yield JSON.parse(text);
    whole = true;
  } finally {
    if (!whole && python.pid) stop(python.pid);
  }
  assert.equal(await ended, 0, "the cases did not all arrive");
}
