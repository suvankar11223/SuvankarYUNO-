import assert from "node:assert/strict";
import { test } from "node:test";

import { conversationOf, emptyState, reduce, requestStamp, transcriptItems } from "../reducer.js";

const C = "c1";
const message = (id, extra = {}) => ({ id, client_message_id: id.replace("m", "k"), text: id, status: "pending", reply: null, generation_id: null, effects: [], ...extra });
const server = (extra = {}) => ({
  conversation_id: C, transcript: [], active: null, conversations: [], reminders: [], facts: [],
  settings: { timezone: "UTC", cloud_enabled: false }, models: {}, ...extra,
});
const event = (type, revision, extra = {}) => ({
  type: "socket.event",
  event: { type, session_id: C, generation_id: `g${revision}`, revision, ...extra },
});
const run = (state, ...actions) => actions.reduce(reduce, state);
const start = () => run(emptyState(), { type: "conversation.selected", id: C }, { type: "server.state", state: server() });
const conv = (state) => conversationOf(state, C);
const delta = (revision, offset, text) => event("text.delta", revision, { offset, text });
const accepted = (revision) => event("turn.accepted", revision, { turn_id: `m${revision}` });
const load = (state, extra) =>
  reduce(state, { type: "server.state", state: server(extra), stamp: requestStamp(state, C) });

test("deltas append in order", () => {
  const s = run(start(), accepted(1), delta(1, 0, "Hel"), delta(1, 3, "lo"));
  assert.equal(conv(s).active.text, "Hello");
});

test("events of a lower revision are ignored, whatever their type", () => {
  const s = run(start(), accepted(1), delta(1, 0, "old"), accepted(2), delta(2, 0, "new"));
  for (const late of [
    delta(1, 3, " tail"), delta(1, 0, "x"), accepted(1), event("generation.reset", 1, { reason: "r" }),
    event("generation.completed", 1, { response: "old reply" }), event("generation.failed", 1, { error: "e" }),
    event("route.selected", 1, { provider: "cloud", reason: "r" }), event("generation.stopped", 1),
  ]) assert.equal(reduce(s, late), s);
});

test("a superseded reply is set aside and never joined to the new one", () => {
  const s = run(start(), accepted(1), delta(1, 0, "Old part"), accepted(2), delta(2, 0, "New"));
  assert.equal(conv(s).active.text, "New");
  assert.deepEqual(conv(s).interrupted.map((r) => [r.text, r.kind]), [["Old part", "redirected"]]);
  const done = load(run(s, event("generation.completed", 2, { response: "New reply" })), {
    transcript: [message("m1", { status: "replaced" }), message("m2", { status: "answered", reply: "New reply", generation_id: "g2" })],
  });
  assert.deepEqual(transcriptItems(conv(done)).map((i) => i.type), ["message", "message", "reply"]);
});

test("an offset gap asks for state and does not append", () => {
  let s = load(run(start(), accepted(1), delta(1, 0, "abc")), {
    active: { generation_id: "g1", revision: 1, text: "abc", route: null }, transcript: [message("m1")],
  });
  assert.equal(conv(s).needsSync, false);
  s = reduce(s, delta(1, 6, "ghi"));
  assert.equal(conv(s).active.text, "abc");
  assert.equal(conv(s).needsSync, true);
  s = load(s, { active: { generation_id: "g1", revision: 1, text: "abcdefghi", route: null }, transcript: [message("m1")] });
  assert.equal(conv(s).active.text, "abcdefghi");
  assert.equal(conv(s).needsSync, false);
  s = run(s, delta(1, 6, "ghi")); // the socket catching up with the state
  assert.equal(conv(s).active.text, "abcdefghi");
  assert.equal(conv(s).needsSync, false);
});

test("reset clears the partial text and a state requested before it cannot restore it", () => {
  let s = run(start(), accepted(1), delta(1, 0, "first try"));
  const stamp = requestStamp(s, C);
  s = run(s, event("generation.reset", 1, { reason: "The model failed." }));
  assert.equal(conv(s).active.text, "");
  s = reduce(s, { type: "server.state", stamp, state: server({ active: { generation_id: "g1", revision: 1, text: "first try", route: null } }) });
  assert.equal(conv(s).active.text, "");
  assert.equal(conv(s).needsSync, true);
  assert.equal(conv(run(s, delta(1, 0, "second"))).active.text, "second");
});

test("completed replaces the streamed text", () => {
  const s = run(start(), accepted(1), delta(1, 0, "I moved it"), event("generation.completed", 1, { response: "I could not move it." }));
  assert.equal(conv(s).active, null);
  assert.equal(conv(s).finished.text, "I could not move it.");
  assert.equal(conv(run(s, delta(1, 10, " to six"))).finished.text, "I could not move it.");
});

test("a stop for an old generation leaves the new reply alone", () => {
  const s = run(start(), accepted(1), accepted(2), delta(2, 0, "New"));
  const stop = { type: "socket.event", event: { type: "generation.stopped", session_id: C, generation_id: "g1" } };
  assert.equal(reduce(s, stop), s);
  assert.equal(reduce(s, { type: "stop.confirmed", conversation_id: C, generation_id: "g1" }), s);
  const stopped = reduce(s, { type: "stop.confirmed", conversation_id: C, generation_id: "g2" });
  assert.equal(conv(stopped).active, null);
  assert.equal(conv(stopped).interrupted[0].kind, "stopped");
  assert.equal(conv(run(stopped, delta(2, 3, "er"))).active, null);
});

test("reconnecting refetches, and a mid-stream reply resumes from the state", () => {
  let s = run(start(), accepted(1), delta(1, 0, "Hello"));
  s = reduce(s, { type: "socket.connected" });
  assert.equal(conv(s).needsSync, true);
  s = load(s, { transcript: [message("m1")], active: { generation_id: "g1", revision: 1, text: "Hello there", route: null } });
  assert.equal(conv(s).active.text, "Hello there");
  assert.equal(conv(run(s, delta(1, 11, ", friend"))).active.text, "Hello there, friend");
});

test("a reply that ended while disconnected is taken from the state", () => {
  let s = run(start(), accepted(1), delta(1, 0, "Hel"), { type: "socket.connected" });
  s = load(s, { transcript: [message("m1", { status: "answered", reply: "Hello.", generation_id: "g1" })] });
  assert.equal(conv(s).active, null);
  assert.deepEqual(transcriptItems(conv(s)).map((i) => i.type), ["message", "reply"]);
});

test("a first load resumes a running reply", () => {
  let s = load(reduce(emptyState(), { type: "conversation.selected", id: C }), {
    transcript: [message("m7")], active: { generation_id: "g7", revision: 7, text: "Half", route: null },
  });
  s = run(s, delta(6, 0, "stale"), delta(7, 4, " more"));
  assert.equal(conv(s).active.text, "Half more");
  assert.equal(conv(s).active.turn_id, "m7");
});

test("a state requested before a newer turn cannot end that turn", () => {
  let s = start();
  const stamp = requestStamp(s, C);
  s = run(s, accepted(1), delta(1, 0, "Hi"));
  s = reduce(s, { type: "server.state", state: server(), stamp });
  assert.equal(conv(s).active.text, "Hi");
  assert.equal(conv(s).needsSync, true);
});

test("a state requested before a control's answer cannot bring the old reminders back", () => {
  let s = start();
  const stamp = requestStamp(s, C);
  s = run(s, { type: "workspace.updated", reminders: [{ id: "new" }] });
  s = reduce(s, { type: "server.state", state: server({ reminders: [{ id: "old" }] }), stamp });
  assert.deepEqual(s.reminders, [{ id: "new" }]);
  assert.equal(conv(s).needsSync, true);
});

test("sending: failure keeps the same id, acceptance starts the reply, state replaces the local copy", () => {
  const id = { conversation_id: C, client_message_id: "k1" };
  let s = run(start(), { type: "send.started", ...id, text: "hi", privacy: "auto" }, { type: "send.failed", ...id, error: "offline" });
  assert.equal(conv(s).outbox[0].status, "failed");
  s = run(s, { type: "send.started", ...id, text: "hi", privacy: "auto" });
  assert.equal(conv(s).outbox.length, 1);
  const result = { duplicate: false, generation_id: "g1", revision: 1, turn_id: "m1", private: false };
  s = run(s, { type: "send.accepted", ...id, result });
  assert.equal(conv(s).active.generation_id, "g1");
  assert.deepEqual(transcriptItems(conv(s)).map((i) => i.type), ["outgoing", "active"]);
  s = load(s, { transcript: [message("m1")], active: { generation_id: "g1", revision: 1, text: "", route: null } });
  assert.deepEqual(transcriptItems(conv(s)).map((i) => i.type), ["message", "active"]);
});

test("a duplicate acceptance does not revive a finished generation", () => {
  const id = { conversation_id: C, client_message_id: "k1" };
  const s = run(start(), { type: "send.started", ...id, text: "hi", privacy: "auto" },
    { type: "send.accepted", ...id, result: { duplicate: true, generation_id: "g1", revision: 1, turn_id: "m1" } });
  assert.equal(conv(s).active, null);
  assert.equal(conv(s).needsSync, true);
});

test("the HTTP answer arriving after the socket keeps the streamed text", () => {
  const id = { conversation_id: C, client_message_id: "k1" };
  const s = run(start(), { type: "send.started", ...id, text: "hi", privacy: "auto" }, accepted(1), delta(1, 0, "Hey"),
    { type: "send.accepted", ...id, result: { duplicate: false, generation_id: "g1", revision: 1, turn_id: "m1" } });
  assert.equal(conv(s).active.text, "Hey");
});

test("a failed reply leaves the message unanswered, with the reason", () => {
  let s = run(start(), accepted(1), event("generation.failed", 1, { error: "Ollama is not running." }));
  s = load(s, { transcript: [message("m1")] });
  const last = transcriptItems(conv(s)).at(-1);
  assert.deepEqual([last.type, last.error], ["unanswered", "Ollama is not running."]);
});

test("events of another conversation do not touch this one", () => {
  const s = run(start(), accepted(1), delta(1, 0, "Hi"));
  const other = reduce(s, { type: "socket.event", event: { type: "turn.accepted", session_id: "c2", generation_id: "x", revision: 9 } });
  assert.equal(conv(other), conv(s));
});

test("a stored message whose answer was lost is shown once", () => {
  const id = { conversation_id: C, client_message_id: "k1" };
  let s = run(start(), { type: "send.started", ...id, text: "hi", privacy: "auto" }, { type: "send.failed", ...id, error: "lost" });
  s = load(s, { transcript: [message("m1")] });
  assert.equal(conv(s).outbox.length, 0);
});

test("the timeline holds only reported steps, once each, and ends with the reply", () => {
  const ev = (type, extra = {}) => ({ type, session_id: "c", generation_id: "g1", revision: 1, ...extra });
  let s = { ...emptyState(), current: "c" };
  const events = [ev("turn.accepted"), ev("generation.phase", { phase: "memory" }), ev("route.selected", { provider: "local" }),
    ev("text.delta", { offset: 0, text: "Hi" }), ev("text.delta", { offset: 2, text: "!" }), ev("generation.phase", { phase: "checking" }),
    ev("generation.phase", { phase: "saving" }), ev("generation.completed", { response: "Hi!" }), ev("text.delta", { offset: 3, text: "late" })];
  events.forEach((event, at) => { s = reduce(s, { type: "socket.event", event, at }); });
  const { run } = conversationOf(s);
  assert.deepEqual(run.steps.map((x) => x.name), ["thinking", "memory", "model", "streaming", "checking", "saving", "completed"]);
  assert.equal(run.done, true);
  s = reduce(s, { type: "socket.event", at: 20, event: { ...ev("turn.accepted"), generation_id: "g2", revision: 2 } });
  assert.deepEqual(conversationOf(s).run.steps.map((x) => x.name), ["thinking"]);
});
