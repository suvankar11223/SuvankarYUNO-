/* Conversation state as pure functions: no DOM, no network, no clock.

   Two sources feed it. Socket events are fast but can be late, lost or repeated. GET /api/state is the
   truth but can be overtaken by events while it travels. So every change of generation bumps an `epoch`;
   a state response that was requested in an older epoch is not applied, it only asks for a newer one. */

export function emptyConversation() {
  return {
    revision: 0, // highest generation revision seen
    epoch: 0,
    loaded: false,
    needsSync: false,
    transcript: [],
    active: null, // {generation_id, revision, turn_id, text, route, phase, notice}
    finished: null, // a completed reply that the transcript does not hold yet
    interrupted: [], // partial replies that ended early, kept on screen for a moment
    failure: null, // {generation_id, error}
    run: null, // what the server reported about the newest reply: {generation_id, steps: [{name, at}], done}
    outbox: [], // messages this tab sent that the transcript does not hold yet
  };
}

export function emptyState() {
  return {
    current: null,
    conversations: {},
    workspaceEpoch: 0,
    list: [],
    reminders: [],
    facts: [],
    settings: null,
    models: null,
  };
}

export const conversationOf = (state, id = state.current) => state.conversations[id] || emptyConversation();

/** What a request must remember so that its answer can be recognised as out of date. */
export const requestStamp = (state, id = state.current) => ({
  conversation: conversationOf(state, id).epoch,
  workspace: state.workspaceEpoch,
});

export function reduce(state, action) {
  switch (action.type) {
    case "conversation.selected":
      return { ...state, current: action.id };
    case "server.state":
      return applyServerState(state, action.state, action.stamp);
    case "socket.connected": {
      // Events sent while disconnected are never replayed.
      const conversations = {};
      for (const [id, c] of Object.entries(state.conversations)) conversations[id] = { ...c, needsSync: true };
      return { ...state, conversations };
    }
    case "socket.event":
      if (!action.event.session_id) return state;
      return update(state, action.event.session_id, (c) => {
        const after = applyEvent(c, action.event);
        return after === c ? c : { ...after, run: recordStep(c, after, action.event, action.at) };
      });
    case "workspace.updated": {
      const { reminders = state.reminders, facts = state.facts, settings = state.settings } = action;
      return { ...state, reminders, facts, settings, workspaceEpoch: state.workspaceEpoch + 1 };
    }
    case "send.started":
      return update(state, action.conversation_id, (c) => {
        const { client_message_id, text, privacy } = action;
        const entry = { client_message_id, text, privacy, status: "sending", error: null, turn_id: null };
        const known = c.outbox.some((m) => m.client_message_id === client_message_id);
        return {
          ...c,
          outbox: known
            ? c.outbox.map((m) => (m.client_message_id === client_message_id ? { ...m, status: "sending", error: null } : m))
            : [...c.outbox, entry],
        };
      });
    case "send.failed":
      return update(state, action.conversation_id, (c) => ({
        ...c,
        outbox: c.outbox.map((m) =>
          m.client_message_id === action.client_message_id ? { ...m, status: "failed", error: action.error } : m),
      }));
    case "send.dropped":
      return update(state, action.conversation_id, (c) => ({
        ...c,
        outbox: c.outbox.filter((m) => m.client_message_id !== action.client_message_id),
      }));
    case "send.accepted":
      return update(state, action.conversation_id, (c) => applyAccepted(c, action));
    case "retry.accepted":
      return update(state, action.conversation_id, (c) => {
        if (action.result.revision <= c.revision) return { ...c, needsSync: true };
        return { ...begin(c, { ...action.result, turn_id: newestPending(c.transcript) }), needsSync: true };
      });
    case "stop.confirmed":
      return update(state, action.conversation_id, (c) => endStopped(c, action.generation_id));
    case "sync.requested":
      return update(state, action.conversation_id, (c) => ({ ...c, needsSync: true }));
    default:
      return state;
  }
}

const update = (state, id, change) => {
  const before = conversationOf(state, id);
  const after = change(before);
  return after === before ? state : { ...state, conversations: { ...state.conversations, [id]: after } };
};

const newestPending = (transcript) => transcript.findLast((m) => m.status === "pending")?.id ?? null;

/** End the running reply without finishing it. Its text is kept apart, never continued. */
function setAside(c, kind) {
  if (!c.active) return c;
  const { generation_id, turn_id, text } = c.active;
  const interrupted = text ? [...c.interrupted, { generation_id, turn_id, text, kind }] : c.interrupted;
  return { ...c, active: null, interrupted };
}

function begin(c, { generation_id, revision, turn_id = null }) {
  const cleared = { ...c, interrupted: c.interrupted.filter((r) => r.kind === "redirected") };
  return {
    ...setAside(cleared, "redirected"),
    active: { generation_id, revision, turn_id, text: "", route: null, phase: null, notice: null },
    revision,
    finished: null,
    failure: null,
    epoch: c.epoch + 1,
  };
}

function applyAccepted(c, { client_message_id, result }) {
  const outbox = c.outbox.map((m) =>
    m.client_message_id === client_message_id
      ? { ...m, status: "sent", error: null, turn_id: result.turn_id, is_private: result.private }
      : m);
  const next = { ...c, outbox, needsSync: true };
  // A duplicate names a generation that may have ended long ago; only the server knows.
  if (result.duplicate || result.revision < c.revision) return next;
  if (result.revision === c.revision) {
    // The socket was faster than the HTTP answer.
    return c.active ? { ...next, active: { ...c.active, turn_id: result.turn_id } } : next;
  }
  return begin(next, result);
}

function endStopped(c, generation_id) {
  if (c.active?.generation_id !== generation_id) return c;
  return { ...setAside(c, "stopped"), epoch: c.epoch + 1, needsSync: true };
}

const STEP_OF_EVENT = {
  "turn.accepted": "thinking", "route.selected": "model", "text.delta": "streaming", "generation.reset": "again",
  "generation.completed": "completed", "generation.failed": "failed", "generation.stopped": "stopped",
};
const LAST_STEPS = ["completed", "failed", "stopped", "interrupted"];

/** The steps of the newest reply, exactly as events announced them. Nothing is inferred or filled in. */
function recordStep(before, after, e, at) {
  const name = e.type === "generation.phase" ? e.phase : STEP_OF_EVENT[e.type];
  let { run } = after;
  if (after.active && run?.generation_id !== after.active.generation_id)
    run = { generation_id: after.active.generation_id, steps: [], done: false };
  if (!name || !run || run.done || run.generation_id !== e.generation_id || run.steps.at(-1)?.name === name) return run;
  const step = { name, at, detail: e.type === "route.selected" ? e.provider : e.reason ?? e.error ?? null };
  return { ...run, steps: [...run.steps, step], done: LAST_STEPS.includes(name) };
}

function applyEvent(c, e) {
  // A few events carry no revision. They can still only end the generation they name.
  if (e.revision === undefined) {
    if (c.active?.generation_id !== e.generation_id) return c;
  } else {
    if (e.revision < c.revision) return c;
    if (e.revision > c.revision) c = { ...begin(c, e), needsSync: true };
    else if (c.active?.generation_id !== e.generation_id) return c; // already settled
  }
  const ended = { epoch: c.epoch + 1, needsSync: true, active: null };
  const redirectedGone = c.interrupted.filter((r) => r.kind !== "redirected");
  switch (e.type) {
    case "turn.accepted":
      return { ...c, needsSync: true, active: { ...c.active, text: "", turn_id: e.turn_id ?? c.active.turn_id } };
    case "route.selected":
      return { ...c, active: { ...c.active, phase: "model", route: { provider: e.provider, reason: e.reason } } };
    case "text.delta": {
      const { text } = c.active;
      if (e.offset === text.length) return { ...c, active: { ...c.active, text: text + e.text } };
      // A state response can be ahead of the socket. Text we already show needs no refetch.
      if (text.slice(e.offset, e.offset + e.text.length) === e.text) return c;
      return { ...c, needsSync: true };
    }
    case "generation.phase":
      return { ...c, active: { ...c.active, phase: e.phase } };
    case "generation.reset":
      return { ...c, epoch: c.epoch + 1, active: { ...c.active, text: "", route: null, phase: null, notice: e.reason } };
    case "generation.completed": {
      const { generation_id, turn_id, route } = c.active;
      return { ...c, ...ended, interrupted: redirectedGone, finished: { generation_id, turn_id, route, text: e.response } };
    }
    case "generation.failed":
      return { ...c, ...ended, interrupted: redirectedGone, failure: { generation_id: e.generation_id, error: e.error } };
    case "generation.stopped":
      return endStopped(c, e.generation_id);
    default:
      return c;
  }
}

function applyServerState(state, s, stamp = {}) {
  const next = {
    ...state,
    list: s.conversations,
    models: s.models,
  };
  const workspaceOutdated = stamp.workspace !== undefined && stamp.workspace !== state.workspaceEpoch;
  if (!workspaceOutdated) Object.assign(next, { reminders: s.reminders, facts: s.facts, settings: s.settings });
  return update(next, s.conversation_id, (c) => {
    const merged = mergeConversation(c, s, stamp.conversation);
    return workspaceOutdated ? { ...merged, needsSync: true } : merged;
  });
}

function mergeConversation(c, s, epoch) {
  if (epoch !== undefined && epoch !== c.epoch) return { ...c, needsSync: true };
  if (s.active && s.active.revision < c.revision) return { ...c, needsSync: true };

  const known = new Set(s.transcript.map((m) => m.client_message_id));
  let next = { ...c };
  if (s.active) {
    if (s.active.generation_id !== c.active?.generation_id) next = begin(next, s.active);
    const shown = next.active.text;
    next.active = {
      ...next.active,
      // Shorter but identical so far: deltas arrived while this response travelled.
      text: shown.startsWith(s.active.text) ? shown : s.active.text,
      route: s.active.route ?? next.active.route,
      turn_id: next.active.turn_id ?? newestPending(s.transcript),
    };
  } else {
    next.active = null;
    next.interrupted = c.interrupted.filter((r) => r.kind !== "redirected");
  }
  return {
    ...next,
    loaded: true,
    needsSync: false,
    transcript: s.transcript,
    outbox: c.outbox.filter((m) => !known.has(m.client_message_id)),
    finished: null,
    failure: newestPending(s.transcript) ? next.failure : null,
  };
}

/** The conversation as an ordered list of things to draw. */
export function transcriptItems(c) {
  const items = [];
  const placed = new Set();
  const extras = (turn_id) => {
    for (const r of c.interrupted) {
      if (r.turn_id !== turn_id || placed.has(r)) continue;
      placed.add(r);
      items.push({ type: "interrupted", key: `i:${r.generation_id}`, reply: r });
    }
    for (const [type, r] of [["finished", c.finished], ["active", c.active]]) {
      if (!r || r.turn_id !== turn_id || placed.has(r)) continue;
      placed.add(r);
      items.push({ type, key: `r:${r.generation_id}`, reply: r });
    }
  };
  const busy = Boolean(c.active || c.finished);
  const unanswered = busy ? null : newestPending(c.transcript);
  for (const m of c.transcript) {
    items.push({ type: "message", key: `m:${m.id}`, message: m });
    if (m.reply !== null) items.push({ type: "reply", key: `r:${m.generation_id}`, message: m });
    extras(m.id);
    if (m.id === unanswered) {
      items.push({
        type: "unanswered",
        key: `u:${m.id}`,
        count: c.transcript.filter((x) => x.status === "pending").length,
        error: c.failure?.error ?? m.error ?? null,
      });
    }
  }
  for (const m of c.outbox) {
    items.push({ type: "outgoing", key: `o:${m.client_message_id}`, message: m });
    if (m.turn_id) extras(m.turn_id);
  }
  for (const r of [...c.interrupted, c.finished, c.active]) if (r && !placed.has(r)) extras(r.turn_id);
  return items;
}
