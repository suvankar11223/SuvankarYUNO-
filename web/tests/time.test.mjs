import assert from "node:assert/strict";
import { test } from "node:test";

import { formatWhen, fromInput, toInput } from "../time.js";

test("wall time round-trips in any zone, through clock changes", () => {
  for (const zone of ["Asia/Kolkata", "America/New_York", "UTC", "Pacific/Chatham"])
    for (let ms = Date.UTC(2026, 0, 1); ms < Date.UTC(2027, 0, 1); ms += 5 * 3_600_000) {
      const wall = toInput(ms, zone);
      assert.equal(toInput(fromInput(wall, zone), zone), wall);
    }
});

test("a time the clock skips is refused", () => {
  assert.equal(fromInput("2026-03-08T02:30", "America/New_York"), null);
  assert.equal(fromInput("", "UTC"), null);
});

test("nearby days are named in the chosen zone", () => {
  const now = Date.UTC(2026, 0, 1, 20, 0); // already 2 January in Kolkata
  assert.match(formatWhen(Date.UTC(2026, 0, 2, 5, 0), "Asia/Kolkata", now), /^Today/);
  assert.match(formatWhen(Date.UTC(2026, 0, 2, 5, 0), "UTC", now), /^Tomorrow/);
});
