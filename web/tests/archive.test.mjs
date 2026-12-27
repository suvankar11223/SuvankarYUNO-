import assert from "node:assert/strict";
import test from "node:test";

import { factHistory, replacedValues, searchMessages } from "../archive.js";

const saved = (value) => ({ kind: "memory_saved", attribute: "home_city", topic: "", value });
const message = (text, reply, at, effects = []) => ({ text, reply, created_at: at, replied_at: reply && at + 1, effects });
const data = { conversations: [
  { id: "a", title: "Moving", messages: [message("I live in Pune", "Noted.", 10, [saved("Pune")])] },
  { id: "b", title: "Later", messages: [message("I moved to Mumbai", "Changed.", 20, [saved("Mumbai")]), message("Pune trip?", null, 30)] },
] };

test("a fact's history lists what replies saved, newest first", () => {
  const history = factHistory(data, { attribute: "home_city", topic: "" });
  assert.deepEqual(history.map((e) => [e.value, e.conversation_id, e.at]), [["Mumbai", "b", 21], ["Pune", "a", 11]]);
  assert.deepEqual(factHistory(data, { attribute: "diet", topic: "" }), []);
});

test("search covers messages and replies, ignores case and survives missing replies", () => {
  assert.deepEqual(searchMessages(data, "PUNE").map((h) => [h.conversation_id, h.by]), [["b", "You"], ["a", "You"]]);
  assert.deepEqual(searchMessages(data, "changed").map((h) => h.by), ["YUNO"]);
  assert.equal(searchMessages(data, "e", 2).length, 2);
});

test("a result reads as plain words, shows where it was cut, and names its place", () => {
  const reply = `## Plan\n\n- **Rest** *often*\n${"word ".repeat(60)}`;
  const said = { ...message("Plan?", reply, 10), id: "m1", generation_id: "g1", reply_private: true };
  const [hit] = searchMessages({ conversations: [{ id: "a", title: "T", messages: [said] }] }, "rest often");
  assert.equal(hit.text.startsWith("Plan Rest often word"), true, hit.text);
  assert.equal(hit.text.endsWith("…"), true);
  assert.deepEqual([hit.id, hit.is_private], ["g1", true]);
});

test("replaced values leave out today's value, and facts that were never corrected", () => {
  const city = { attribute: "home_city", topic: "", value: "Mumbai", corrections: 1 };
  assert.deepEqual(replacedValues(data, [city]).map((e) => e.value), ["Pune"]);
  assert.deepEqual(replacedValues(data, [{ ...city, corrections: 0 }]), []);
  // Typed in by hand after both: then both chat values are old.
  const typed = { ...city, value: "Goa", corrections: 2, edited_by_hand: true };
  assert.deepEqual(replacedValues(data, [typed]).map((e) => e.value), ["Mumbai", "Pune"]);
});
