/* Wires the reducer, the network and the page together. */

import { announce, h, icon, keyed } from "./dom.js";
import { ApiError, EventSocket, api, control, newId } from "./net.js";
import { activityPanel, memoryPanel, remindersPanel, settingsPanel } from "./panels.js";
import { conversationOf, emptyState, reduce, requestStamp, transcriptItems } from "./reducer.js";
import { formatWhen, formatWhenInline } from "./time.js";
import { transcriptNodes } from "./transcript.js";

const $ = (id) => document.getElementById(id);
const EXAMPLES = [
  "Remind me tomorrow at 5 pm to call Nisha",
  "Remember that I prefer short answers",
  "Help me plan a two-hour study session",
];

let state = emptyState();
let ready = false; // the first state has arrived
let online = true;
let startProblem = null;
let notice = null; // {text} about an action that failed
let waiting = false; // retry or discard is on its way
let pinned = true; // the reader is at the bottom, so follow new text

// --- Storage that may be unavailable: private windows and strict settings throw ---

const stored = (area, key) => { try { return window[area].getItem(key); } catch { return null; } };
const store = (area, key, value) => { try { window[area].setItem(key, value); } catch { /* not kept */ } };

// --- State changes ---

let drawing = false;
function dispatch(action) {
  const before = state;
  state = reduce(state, action);
  if (state !== before) announceReplies(before);
  if (!drawing) {
    drawing = true;
    queueMicrotask(() => { drawing = false; draw(); });
  }
  if (ready && conversationOf(state).needsSync) scheduleSync(0);
}

function announceReplies(before) {
  const was = conversationOf(before);
  const now = conversationOf(state);
  if (now.finished && now.finished !== was.finished) announce(`YUNO replied: ${now.finished.text}`);
  else if (now.failure && now.failure !== was.failure) announce(`No reply. ${now.failure.error}`);
  else if (now.interrupted.length > was.interrupted.length && now.interrupted.at(-1).kind === "stopped") announce("Reply stopped.");
}

// --- Keeping up with the server ---

let syncTimer = null;
let syncing = null;
let syncFailures = 0;

function scheduleSync(wait) {
  if (syncTimer || syncing) return;
  syncTimer = setTimeout(() => { syncTimer = null; sync(); }, wait);
}

/** Fetch state until nothing newer has happened meanwhile. One request at a time, so answers stay in order. */
function sync() {
  syncing ||= (async () => {
    let retryIn = null;
    try {
      const id = state.current;
      const stamp = requestStamp(state, id);
      const answer = await api(`/api/state?conversation_id=${encodeURIComponent(id)}`);
      syncFailures = 0;
      dispatch({ type: "server.state", state: answer, stamp });
      if (conversationOf(state).needsSync || state.current !== id) retryIn = 100;
    } catch (error) {
      if (error.status === 401 || error.status === 404) return start();
      retryIn = Math.min(1000 * 2 ** syncFailures++, 15_000);
    } finally {
      syncing = null;
    }
    if (retryIn !== null) scheduleSync(retryIn);
  })();
  return syncing;
}

const refresh = async () => { await syncing; await sync(); };

// While the socket is down, HTTP may still work. Follow a running reply by asking.
setInterval(() => { if (ready && !online && conversationOf(state).active) scheduleSync(0); }, 2000);

// A model that was missing can appear at any time, and nothing announces it.
setInterval(() => { if (ready && !document.hidden && !state.models.local.ok) scheduleSync(0); }, 20_000);

let offlineTimer = null;
const socket = new EventSocket({
  onEvent(event) {
    if (event.type === "notification") announce(`Reminder due: ${event.title}`);
    if (event.type === "notification" || event.type === "workspace.changed")
      dispatch({ type: "sync.requested", conversation_id: state.current });
    else dispatch({ type: "socket.event", event });
  },
  onStatus(open) {
    if (open) {
      clearTimeout(offlineTimer);
      offlineTimer = null;
      online = true;
      dispatch({ type: "socket.connected" });
    } else if (online) {
      offlineTimer ??= setTimeout(() => { online = false; draw(); }, 1200); // a blip needs no banner
    }
  },
});

async function start() {
  startProblem = null;
  try {
    const { timeZone } = Intl.DateTimeFormat().resolvedOptions();
    let answer = await api("/api/bootstrap", { method: "POST", body: { timezone: timeZone || "UTC" } });
    // The cookie follows the last conversation opened in any tab. This tab keeps its own.
    const mine = stored("sessionStorage", "yuno.conversation");
    if (mine && mine !== answer.conversation_id && answer.conversations.some((c) => c.id === mine))
      answer = await api(`/api/state?conversation_id=${encodeURIComponent(mine)}`);
    // The account this page was showing may be gone. Nothing of it may stay on screen.
    if (!answer.conversations.some((c) => c.id === state.current)) state = emptyState();
    select(answer.conversation_id);
    dispatch({ type: "server.state", state: answer });
    ready = true;
    socket.reconnect();
  } catch (error) {
    startProblem = error.message;
    draw();
  }
}

function select(id) {
  pinned = true;
  store("sessionStorage", "yuno.conversation", id);
  dispatch({ type: "conversation.selected", id });
}

/** Run something the user asked for; say so when it fails. */
async function attempt(what, action) {
  notice = null;
  try {
    return await action();
  } catch (error) {
    if (!(error instanceof ApiError)) throw error;
    notice = { text: `${what} ${error.message}` };
    dispatch({ type: "sync.requested", conversation_id: state.current }); // what is true after all?
    draw();
    return undefined;
  }
}

// --- Sending, stopping, retrying ---

let sending = Promise.resolve();

/** One client_message_id per message. Requests go out in the order they were typed. */
function send({ client_message_id, text, privacy }) {
  const conversation_id = state.current;
  const id = { conversation_id, client_message_id };
  pinned = true;
  dispatch({ type: "send.started", ...id, text, privacy });
  sending = sending.then(async () => {
    try {
      const result = await api("/api/message", {
        method: "POST", body: { client_message_id, text, privacy, conversation_id },
      });
      dispatch({ type: "send.accepted", ...id, result });
    } catch (error) {
      if (error.status === 401 || error.status === 404) { // the account or conversation was deleted
        dispatch({ type: "send.dropped", ...id });
        prompt.value ||= text;
        resize();
        await refresh();
        notice = { text: "That conversation no longer exists. Your message is back in the box, not sent." };
        draw();
      } else dispatch({ type: "send.failed", ...id, error: error.message });
    }
  });
}

const prompt = $("prompt");
const isPrivate = () => $("private").getAttribute("aria-pressed") === "true";

$("composer").addEventListener("submit", (event) => {
  event.preventDefault();
  if (!ready || !prompt.value.trim()) return prompt.focus();
  send({ client_message_id: newId(), text: prompt.value.trim(), privacy: isPrivate() ? "private" : "auto" });
  prompt.value = "";
  resize();
  prompt.focus();
});

function stop() {
  const { active } = conversationOf(state);
  if (!active) return;
  const conversation_id = state.current;
  const query = new URLSearchParams({ generation_id: active.generation_id, conversation_id });
  attempt("The reply was not stopped.", async () => {
    const { stopped } = await api(`/api/stop?${query}`, { method: "POST" });
    // Not stopped means the reply had already ended; the state says how.
    dispatch(stopped
      ? { type: "stop.confirmed", conversation_id, generation_id: active.generation_id }
      : { type: "sync.requested", conversation_id });
  });
  prompt.focus();
}

async function settle(what, path) {
  if (waiting) return;
  waiting = true;
  draw();
  const conversation_id = state.current;
  await attempt(what, async () => {
    const result = await api(`${path}?conversation_id=${encodeURIComponent(conversation_id)}`, { method: "POST" });
    dispatch(path === "/api/retry"
      ? { type: "retry.accepted", conversation_id, result }
      : { type: "sync.requested", conversation_id });
  });
  waiting = false;
  prompt.focus();
  draw();
}

prompt.addEventListener("keydown", (event) => {
  if (event.isComposing) return;
  if (event.key === "Enter" && !event.shiftKey) {
    event.preventDefault();
    $("composer").requestSubmit();
  } else if (event.key === "Escape") stop();
});

function resize() {
  prompt.style.height = "auto";
  prompt.style.height = `${prompt.scrollHeight}px`; // CSS caps it
}
prompt.addEventListener("input", resize);

$("private").addEventListener("click", () => {
  $("private").setAttribute("aria-pressed", String(!isPrivate()));
  draw();
});
$("stop").addEventListener("click", stop);

// --- Conversations ---

const newConversation = () => attempt("No new conversation was started.", async () => {
  closePanel(true);
  const c = conversationOf(state);
  if (!c.loaded || c.transcript.length || c.outbox.length) {
    const { conversation_id } = await api("/api/conversations", { method: "POST" });
    select(conversation_id);
    await refresh();
  }
  prompt.focus();
});

const openConversation = (id) => attempt("The conversation was not opened.", async () => {
  closePanel(true);
  if (id !== state.current) {
    select(id);
    const stamp = requestStamp(state, id);
    const answer = await api(`/api/conversations/${encodeURIComponent(id)}/open`, { method: "POST" });
    dispatch({ type: "server.state", state: answer, stamp });
  }
  prompt.focus();
});

const historyItems = () => state.list.map((c) => ({
  key: c.id,
  sig: JSON.stringify([c.title, c.id === state.current, c.last_at, state.settings.timezone]),
  build: () => h("li", {}, h("button", {
    type: "button", class: "history-item", "data-f": "open",
    "aria-current": c.id === state.current ? "page" : null, onclick: () => openConversation(c.id),
  }, h("span", { class: "history-title" }, c.title || "Empty conversation"),
  h("span", { class: "history-time" }, formatWhen(c.last_at || c.created_at, state.settings.timezone)))),
}));

function conversationsPanel(body) {
  const list = h("ul", { class: "history-list" });
  body.append(list);
  return () => keyed(list, historyItems());
}

$("new-conversation").addEventListener("click", newConversation);

// --- Panel: beside the conversation when there is room, otherwise a full-screen dialog ---

const wide = matchMedia("(min-width: 1000px)");
const PANELS = {
  conversations: ["Conversations", conversationsPanel],
  reminders: ["Reminders", remindersPanel],
  memory: ["Memory", memoryPanel],
  activity: ["Activity", activityPanel],
  settings: ["Settings", settingsPanel],
};
let panel = null; // {name, draw, opener}

function openPanel(name, opener) {
  if (!ready) return;
  const [title, build] = PANELS[name];
  $("panel-title").textContent = title;
  $("panel-body").replaceChildren();
  $("panel-body").scrollTop = 0;
  panel = { name, opener };
  panel.draw = build($("panel-body"), { state: () => state, dispatch, refresh, dismiss, onDeleted });
  layoutPanel();
  draw();
  $("panel-title").focus();
}

function closePanel(quiet = false) {
  if (!panel) return;
  const { opener } = panel;
  panel = null;
  layoutPanel();
  draw();
  if (!quiet) opener.focus();
}

function layoutPanel() {
  if (panel?.name === "conversations" && wide.matches) panel = null; // the list is in the sidebar there
  const modal = Boolean(panel) && !wide.matches;
  $("panel").hidden = !panel;
  $("app").classList.toggle("has-panel", Boolean(panel));
  $("side").inert = modal; // with everything else inert, focus cannot leave the sheet
  $("main").inert = modal;
  if (modal) { $("panel").setAttribute("role", "dialog"); $("panel").setAttribute("aria-modal", "true"); }
  else { $("panel").removeAttribute("role"); $("panel").removeAttribute("aria-modal"); }
  for (const b of document.querySelectorAll("[data-panel]"))
    b.setAttribute("aria-expanded", String(b.dataset.panel === panel?.name));
}
wide.addEventListener("change", layoutPanel);

for (const b of document.querySelectorAll("[data-panel]"))
  b.addEventListener("click", () => (panel?.name === b.dataset.panel ? closePanel() : openPanel(b.dataset.panel, b)));
$("panel-close").addEventListener("click", () => closePanel());
$("panel").addEventListener("keydown", (event) => { if (event.key === "Escape") closePanel(); });

async function onDeleted() {
  closePanel(true);
  ready = false;
  state = emptyState();
  store("localStorage", "yuno.dismissed", "[]");
  draw();
  await start();
  store("localStorage", "yuno.deleted", newId()); // other tabs start over too
  announce("Everything was deleted.");
  prompt.focus();
}

// --- Reminders that are due. They stay until dismissed, also across reloads. ---

const dismissed = () => { try { return new Set(JSON.parse(stored("localStorage", "yuno.dismissed") || "[]")); } catch { return new Set(); } };
const deliveryKey = (r) => `${r.id}:${r.revision}`;

function dismiss(r) {
  const all = [...dismissed(), deliveryKey(r)].slice(-500);
  store("localStorage", "yuno.dismissed", JSON.stringify(all));
  draw();
}
addEventListener("storage", (event) => {
  if (event.key === "yuno.dismissed") draw();
  if (event.key === "yuno.deleted") { closePanel(true); start(); }
});

const markDone = (r) => attempt("The reminder was not marked done.", async () => {
  const answer = await control(`/api/reminders/${r.id}`, { op: "complete", expected_revision: r.revision });
  dispatch({ type: "workspace.updated", reminders: answer.reminders });
  announce("Reminder marked done.");
});

function drawDue() {
  const gone = dismissed();
  const due = state.reminders.filter((r) => r.status === "delivered" && !gone.has(deliveryKey(r)));
  const shown = due.slice(0, 3);
  $("due").hidden = !due.length;
  keyed($("due"), [
    ...shown.map((r) => ({
      key: deliveryKey(r),
      sig: JSON.stringify([r.title, state.settings.timezone]),
      build: () => h("div", { class: "due-item", "data-testid": "due" }, icon("bell"),
        h("p", {}, h("strong", {}, r.title), h("span", {}, `Due ${formatWhenInline(r.due_at, state.settings.timezone)}`)),
        h("div", { class: "actions" },
          h("button", { type: "button", class: "button", onclick: () => markDone(r) }, "Mark done"),
          h("button", { type: "button", class: "button button-quiet", onclick: () => dismiss(r) }, "Dismiss"))),
    })),
    ...(due.length > 3 ? [{
      key: "more", sig: String(due.length),
      build: () => h("p", { class: "due-more" }, `${due.length - 3} more in the reminders panel, under Delivered.`),
    }] : []),
  ]);
}

// --- Drawing ---

function banner(key, text, action, act) {
  return {
    key, sig: text,
    build: () => h("div", { class: "banner", role: "status" }, h("p", {}, text),
      h("button", { type: "button", class: "button", onclick: act }, action)),
  };
}

function drawBanners() {
  const items = [];
  if (startProblem) items.push(banner("start", `YUNO did not start. ${startProblem}`, "Try again", start));
  else if (!online) items.push(banner("offline", "Connection lost. Reconnecting. You can keep writing.", "Reconnect now", () => socket.reconnect()));
  const { models, settings } = state;
  if (ready && !models.local.ok) {
    const covered = settings.cloud_enabled && models.cloud.ok;
    items.push(banner("model", covered
      ? `The local model is unavailable, so private messages cannot be answered. ${models.local.detail}`
      : `YUNO cannot answer right now. ${models.local.detail}`, "Check again", refresh));
  }
  if (notice) items.push(banner("notice", notice.text, "Close", () => { notice = null; draw(); }));
  keyed($("banners"), items);
}

function drawHint(busy) {
  const parts = busy
    ? ["Sending now redirects this reply.", " Escape stops it."]
    : isPrivate() ? ["This message stays on this device."] : ["", "Enter to send, Shift+Enter for a new line"];
  $("hint").replaceChildren(parts[0], h("span", { class: "keys" }, parts[1] || ""));
  $("composer").classList.toggle("is-busy", busy);
}

let drawnSendIcon = "send";

function draw() {
  const c = conversationOf(state);
  const busy = Boolean(c.active);
  drawBanners();
  $("skeleton").hidden = c.loaded || Boolean(startProblem);
  const items = transcriptItems(c);
  $("welcome").hidden = !c.loaded || items.length > 0;
  $("transcript").hidden = !items.length;
  const timezone = state.settings?.timezone || "UTC";
  keyed($("transcript"), transcriptNodes(items, {
    timezone, waiting,
    onRetry: () => settle("No new attempt was started.", "/api/retry"),
    onDiscard: () => settle("Nothing was discarded.", "/api/discard"),
    onResend: send,
    onDrop: (m) => dispatch({ type: "send.dropped", conversation_id: state.current, client_message_id: m.client_message_id }),
  }));
  $("stop").hidden = !busy;
  const sendIcon = busy ? "redirect" : "send";
  if (sendIcon !== drawnSendIcon) {
    $("send").querySelector(".icon").replaceWith(icon(sendIcon));
    drawnSendIcon = sendIcon;
  }
  drawHint(busy);
  if (ready) {
    keyed($("history"), historyItems());
    drawDue();
    const open = state.reminders.filter((r) => ["scheduled", "delivering", "failed"].includes(r.status)).length;
    $("open-count").textContent = open || "";
    panel?.draw();
  }
  follow();
}

// --- Scrolling: follow new text only while the reader is at the end ---

const scroller = $("scroller");
const atEnd = () => scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight < 60;
function follow() {
  if (pinned) scroller.scrollTop = scroller.scrollHeight;
  $("jump").hidden = pinned || atEnd();
}
scroller.addEventListener("scroll", () => { pinned = atEnd(); $("jump").hidden = pinned; }, { passive: true });
$("jump").addEventListener("click", () => { pinned = true; follow(); prompt.focus(); });
new ResizeObserver(follow).observe(scroller);

// --- Start ---

for (const node of document.querySelectorAll("[data-icon]")) node.prepend(icon(node.dataset.icon));
keyed($("examples"), EXAMPLES.map((text) => ({
  key: text, sig: "",
  build: () => h("li", {}, h("button", {
    type: "button",
    onclick: () => { prompt.value = text; resize(); prompt.focus(); },
  }, text)),
})));
layoutPanel();
drawHint(false);
start();
