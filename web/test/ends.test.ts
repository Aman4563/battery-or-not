// A check that finds a difference has to end by itself. Python is still at work then, in processes of
// its own, and any of them that is left would keep the check waiting for good.

import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { test } from "node:test";
import { setTimeout as wait } from "node:timers/promises";
import { fileURLToPath } from "node:url";

const A_MINUTE = 60_000;

/** Whether a process of this group is alive. */
function alive(group: number): boolean {
  try {
    return process.kill(-group, 0);
  } catch {
    return false;
  }
}

test("a difference ends the check within a minute, and all that it started", async () => {
  const check = spawn(process.execPath, ["--test", "test/planted.ts"], {
    cwd: fileURLToPath(new URL("..", import.meta.url)),
    // Without this variable: with it, a check inside a check reports to the outer one.
    env: { ...process.env, NODE_TEST_CONTEXT: undefined },
    stdio: ["ignore", "pipe", "inherit"],
    detached: true,
  });
  let said = "";
  check.stdout.on("data", (text) => (said += text));
  const ended = new Promise<number | null>((done) => check.on("close", done));
  const too_late = new AbortController();
  try {
    const code = await Promise.race([
      ended,
      wait(A_MINUTE, "still running", { signal: too_late.signal }),
    ]);
    assert.equal(code, 1);
    assert.match(said, /the planted difference was found/);
    const group = Number(/group (\d+)/.exec(said)?.[1]);
    assert.ok(group > 1, "no process was started");
    for (let tries = 0; alive(group) && tries < 50; tries += 1) await wait(100);
    assert.equal(alive(group), false, "a process is left");
  } finally {
    too_late.abort();
    for (const group of [check.pid, Number(/group (\d+)/.exec(said)?.[1])])
      if (group && alive(group)) process.kill(-group, "SIGKILL");
  }
});
