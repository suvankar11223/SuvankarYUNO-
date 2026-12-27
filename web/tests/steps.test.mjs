import assert from "node:assert/strict";
import test from "node:test";

import { waitedFor } from "../steps.js";

const run = { generation_id: "g", steps: [{ name: "thinking", at: 0 }] };
const active = { generation_id: "g", text: "", route: { provider: "local" } };

test("the wait is measured from the first step, and explained only when it is long", () => {
  assert.equal(waitedFor(active, run, 2000), "");
  assert.equal(waitedFor(active, run, 6400), "6 s");
  assert.match(waitedFor(active, run, 15_000), /^15 s\. A model on this device can need a while/);
  assert.equal(waitedFor({ ...active, text: "Hi" }, run, 15_000), "15 s");
  assert.equal(waitedFor({ ...active, route: { provider: "cloud" } }, run, 15_000), "15 s");
});

test("a page that joined in the middle does not guess", () => {
  assert.equal(waitedFor(active, { ...run, steps: [{ name: "streaming", at: 0 }] }, 15_000), "");
  assert.equal(waitedFor(active, { ...run, generation_id: "older" }, 15_000), "");
  assert.equal(waitedFor(null, null), "");
});
