/* Wires the reducer, the network and the page together. */

import { dropArchive } from "./archive.js";
import { announce, h, icon, keyed } from "./dom.js";
import { dropDrafts, readDraft, readUnsent, saveUnsent } from "./drafts.js";
import { ApiError, EventSocket, api, control, newId } from "./net.js";
import { openPalette } from "./palette.js";
import { dropPins, isPinned, rereadPins, setPinned } from "./pins.js";
import { conversationOf, emptyState, reduce, requestStamp } from "./reducer.js";
import { formatWhenInline } from "./time.js";
import { button, closeMenu, iconButton, openDialog, openMenu, pageHead, placeToast, startTooltips, toast } from "./ui.js";
import { activityView } from "./views/activity.js";
import { chatView } from "./views/chat.js";
import { conversationsView } from "./views/conversations.js";
import { homeView } from "./views/home.js";
import { memoryView } from "./views/memory.js";
import { remindersView } from "./views/reminders.js";
import { settingsView } from "./views/settings.js";

const $ = (id) => document.getElementById(id);

let state = emptyState();
let ready = false; // the first state has arrived
let online = true;
let startProblem = null;
let notice = null; // {text} about an action that failed
let waiting = false; // retry or discard is on its way

// --- Storage that may be unavailable: private windows and strict settings throw ---

const stored = (area, key) => { try { return window[area].getItem(key); } catch { return null; } };
const store = (area, key, value) => { try { window[area].setItem(key, value); } catch { /* not kept */ } };

// --- State changes ---

let drawing = false;
function dispatch(action) {
  const before = state;
  state = reduce(state, action);
  if (state !== before) announceReplies(before);
  if (ready) saveUnsent(state.conversations);
  if (!drawing) {
    drawing = true;
    queueMicrotask(() => { drawing = false; draw(); });
  }
  if (ready && conversationOf(state).needsSync) scheduleSync(0);
}

function announceReplies(before) {
  const was = conversationOf(before);
  const now = conversationOf(state);
  if (now.finished && now.finished !== was.finished) {
    const { text } = now.finished; // a long one is easier to read in place than to sit through
    announce(`YUNO replied: ${text.length > 400 ? `${text.slice(0, 400).replace(/\s\S*$/, "")}. The rest is in the conversation.` : text}`);
  }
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
    if (event.type === "notification") // others may hear it; one that is not listed is treated as private
      announce(state.reminders.find((r) => r.id === event.action_id)?.is_private === false ? `Reminder due: ${event.title}` : "A private reminder is due.");
    if (event.type === "account.deleted") startOver(GONE);
    else if (event.type === "notification" || event.type === "workspace.changed")
      dispatch({ type: "sync.requested", conversation_id: state.current });
    else dispatch({ type: "socket.event", event, at: Date.now() });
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

/** Messages this tab had not got through before a reload. Their ids stay, so Retry cannot send one twice. */
let unsent = readUnsent();
function restoreUnsent() {
  for (const { text, privacy, ...id } of unsent) {
    if (!state.list.some((c) => c.id === id.conversation_id)) continue;
    if (conversationOf(state, id.conversation_id).transcript.some((m) => m.client_message_id === id.client_message_id)) continue;
    dispatch({ type: "send.started", ...id, text, privacy });
    dispatch({ type: "send.failed", ...id, error: "The page was reloaded before YUNO confirmed it." });
  }
  unsent = [];
}

let starting = null;
/** Load the workspace. One start at a time: a deleted account is reported by several sources at once. */
function start() {
  starting ||= (async () => {
    startProblem = null;
    draw();
    try {
      const { timeZone } = Intl.DateTimeFormat().resolvedOptions();
      let answer = await api("/api/bootstrap", { method: "POST", body: { timezone: timeZone || "UTC" } });
      // The cookie follows the last conversation opened in any tab. This tab keeps its own.
      const mine = route().id || stored("sessionStorage", "yuno.conversation");
      if (mine && mine !== answer.conversation_id && answer.conversations.some((c) => c.id === mine))
        answer = await api(`/api/state?conversation_id=${encodeURIComponent(mine)}`);
      // The account this page was showing may be gone. Nothing of it may stay on screen.
      if (!answer.conversations.some((c) => c.id === state.current)) {
        if (ready) {
          notice = { text: LOST };
          dropPins();
          dropArchive();
          places.clear();
          views = {}; // open pages still hold what was searched and typed there
          shown = null;
          history.replaceState(null, "", "#/"); // the page in the address went with it
        }
        state = emptyState();
      }
      select(answer.conversation_id);
      dispatch({ type: "server.state", state: answer });
      restoreUnsent();
      ready = true;
      socket.reconnect();
      show();
    } catch (error) {
      startProblem = error.message;
      draw();
    } finally {
      starting = null;
    }
  })();
  return starting;
}

const LOST = "This browser can no longer open the workspace that was here. This is a new, empty one.";
const GONE = "The workspace that was open here was deleted. This is a new, empty one.";

/** This account is gone, here or in another tab. Forget everything and begin a new workspace. */
function startOver(why = null) {
  socket.disconnect();
  dropArchive();
  dropDrafts();
  dropPins();
  unsent = [];
  places.clear();
  ready = false;
  state = emptyState();
  views = {};
  shown = null;
  history.replaceState(null, "", "#/"); // no hashchange, which would clear the notice
  notice = why && { text: why };
  return start();
}

function select(id) {
  if (shown === "chat") leave();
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
function send(text, privacy, client_message_id = newId()) {
  const conversation_id = state.current;
  const id = { conversation_id, client_message_id };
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
        await refresh();
        const box = view(route().page === "chat" ? "chat" : "home");
        box.draw(); // the box now belongs to the workspace that is open
        box.composer.fill(text);
        if (privacy === "private") box.composer.setPrivate(true);
        notice = { text: `${notice?.text || "That conversation no longer exists."} Your message is back in the box, not sent.` };
        draw();
      } else dispatch({ type: "send.failed", ...id, error: error.message });
    }
  });
}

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
    // Text that had begun is announced as it is set aside. Without any, this is the only sign.
    if (stopped && !conversationOf(state, conversation_id).interrupted.some((r) => r.generation_id === active.generation_id))
      announce("Reply stopped.");
  });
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
  view("chat").focus();
  draw();
}

// --- Conversations ---

const isEmpty = (c) => !c.title && !conversationOf(state, c.id).transcript.length && !conversationOf(state, c.id).outbox.length;

/** Show a conversation's own page. An empty one is reused, so unused conversations don't pile up. */
const openEmpty = (usable) => attempt("No new conversation was started.", async () => {
  let id = state.list.find(usable)?.id;
  if (id) await load(id);
  else {
    ({ conversation_id: id } = await api("/api/conversations", { method: "POST" }));
    select(id);
    await refresh();
  }
  go(`c/${id}`);
  return id;
});
const newConversation = () => openEmpty(isEmpty);

/** One where nothing is being written either: that text has its own Private setting, which must not change. */
const isUntouched = (c) => {
  const { text, isPrivate } = readDraft(c.id);
  return isEmpty(c) && !text && !isPrivate;
};

async function load(id) {
  if (id === state.current) return;
  const stamp = requestStamp(state, id);
  const answer = await api(`/api/conversations/${encodeURIComponent(id)}/open`, { method: "POST" });
  select(id);
  dispatch({ type: "server.state", state: answer, stamp });
}

/** The first message, written on the home page. False gives the text back to the box. */
async function startConversation(text, privacy) {
  const id = await openEmpty(isUntouched);
  if (!id) return false;
  const { composer, draw: drawChat } = view("chat");
  drawChat(); // the box now belongs to this conversation
  composer.setPrivate(privacy === "private"); // the choice moves along with the writer
  view("home").composer.setPrivate(false);
  send(text, privacy);
  return true;
}

// --- Pages. The address says which one is open, so back, reload and bookmarks work. ---

const PAGES = {
  "": ["Home", "home", homeView],
  conversations: ["Conversations", "chat", conversationsView],
  memory: ["Memory", "bookmark", memoryView],
  reminders: ["Reminders", "bell", remindersView],
  activity: ["Activity", "pulse", activityView],
  settings: ["Settings", "sliders", settingsView],
};

function route() {
  const path = location.hash.replace(/^#\/?/, "");
  const chat = path.match(/^c\/([\w-]+)(?:\/([\w-]+))?$/); // c/<conversation>, or c/<conversation>/<message> from search
  if (chat) return { page: "chat", id: chat[1], at: chat[2] };
  return { page: path && Object.hasOwn(PAGES, path) ? path : "home" };
}

function go(path) {
  const hash = `#/${path}`;
  if (location.hash !== hash) location.hash = hash; // show() follows from the hashchange event
  else show();
}

const theme = {
  get: () => document.documentElement.dataset.theme || "system",
  set(value) {
    store("localStorage", "yuno.theme", value);
    applyTheme(value);
  },
};
/** The browser's own bar takes the colour of the sidebar and the phone tabs. */
function paintBrowser() {
  document.querySelector('meta[name="theme-color"]').content = getComputedStyle($("tabs")).backgroundColor;
}
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", paintBrowser);
function applyTheme(value) {
  if (value === "light" || value === "dark") document.documentElement.dataset.theme = value;
  else delete document.documentElement.dataset.theme;
  paintBrowser();
  if (ready) draw();
}

let views = {}; // built when first opened, then kept, so drafts and open editors survive
function view(name) {
  if (views[name]) return views[name];
  const build = name === "chat" ? chatView : PAGES[name === "home" ? "" : name][2];
  views[name] = build({
    state: () => state, dispatch, refresh, dismiss, onDeleted, go, theme, online: () => online,
    newConversation, startConversation, send, stop, settle, isWaiting: () => waiting,
    pin, exportData, sideWidth, setSideWidth,
  });
  views[name].node.classList.add("view", "scrolls");
  views[name].node.dataset.view = name;
  return views[name];
}

const mouse = matchMedia("(hover: hover) and (pointer: fine)");
let shown = null;

/** How far each page and conversation was scrolled, so that Back returns to the same place. */
const places = new Map();
function leave() {
  if (shown) places.set(shown === "chat" ? state.current : shown, view(shown).place ? view(shown).place() : view(shown).node.scrollTop);
}

/** Bring the page in the address on screen, and move the focus into it. */
async function show() {
  if (!ready) return;
  const { page, id, at } = route();
  if (id && id !== state.current) {
    try {
      await load(id);
    } catch (error) {
      if (!(error instanceof ApiError)) throw error;
      if (route().id !== id) return;
      if (error.status === 401) return start();
      notice = { text: error.status === 404 ? "That conversation no longer exists." : `The conversation was not opened. ${error.message}` };
      dispatch({ type: "sync.requested", conversation_id: state.current });
      history.replaceState(null, "", "#/conversations"); // Back must not lead here again
      return show();
    }
    if (route().id !== id) return; // the reader went elsewhere meanwhile
  }
  const next = view(page);
  const moved = shown !== null;
  shown = page;
  const swapped = $("main").firstElementChild !== next.node;
  if (swapped) $("main").replaceChildren(next.node);
  draw();
  next.composer?.resize();
  if (page === "chat") next.arrive(places.get(id ?? state.current), at);
  else if (swapped) next.node.scrollTop = places.get(page) ?? 0;
  if (next.focus && mouse.matches) next.focus();
  else if (moved) next.node.querySelector("h1[tabindex]")?.focus({ preventScroll: true });
}
addEventListener("hashchange", () => { notice = null; leave(); show(); });

async function onDeleted() {
  store("localStorage", "yuno.dismissed", "[]");
  await startOver();
  notice = null; // the server also told this tab, but it is no news here
  draw();
  store("localStorage", "yuno.deleted", newId()); // other tabs start over too
  toast("Everything was deleted.");
}

// --- The frame around the pages ---

const commands = () => [
  { label: "New conversation", icon: "compose", keys: "Ctrl Shift O", run: newConversation },
  ...Object.entries(PAGES).map(([path, [label, name]]) => ({ label, icon: name, run: () => go(path) })),
  { label: "Show or hide the sidebar", icon: "sidebar", keys: "Ctrl \\", run: () => toggleSide() },
  { label: "Keyboard shortcuts", icon: "keyboard", run: () => showShortcuts() },
  ...(canPin() ? [{ label: isPinned(state.current) ? "Unpin this conversation" : "Pin this conversation", icon: "pin", typed: true, run: () => pin(state.current) }] : []),
  ...["Light", "Dark", "System"].map((name) => ({ label: `${name} theme`, icon: "theme", typed: true, run: () => theme.set(name.toLowerCase()) })),
  { label: "Export your data", icon: "download", typed: true, also: "backup download", run: exportData },
  { label: "Delete your data", icon: "sliders", typed: true, run: () => go("settings") },
  { label: `Local model: ${state.models.local.detail}`, icon: "sliders", typed: true, run: () => go("settings") },
  { label: `Cloud model: ${state.settings.cloud_enabled ? state.models.cloud.detail : "switched off"}`, icon: "sliders", typed: true, run: () => go("settings") },
];
const search = () => { if (ready) openPalette({ state: () => state, go, commands }); };

function toggleSide(hidden = !$("app").classList.contains("no-side")) {
  closeMenu(); // it hangs on a button in the sidebar
  const inside = $("side").contains(document.activeElement);
  const onShow = document.activeElement === showSide;
  $("app").classList.toggle("no-side", hidden);
  $("side").inert = hidden;
  store("localStorage", "yuno.side", hidden ? "hidden" : "shown");
  draw();
  if (hidden && inside) showSide.focus();
  if (!hidden && onShow) $("side").querySelector(".icon-button").focus();
}

const canPin = () => shown === "chat" && Boolean(state.list.find((c) => c.id === state.current)?.title);
function pin(id) {
  setPinned(id, !isPinned(id));
  toast(isPinned(id) ? "Pinned in this browser." : "Unpinned.");
  draw();
}

/** Fetched here and not by a plain link, which would save an error page as if it were the export. */
const exportData = () => attempt("Your data was not exported.", async () => {
  const href = URL.createObjectURL(new Blob([JSON.stringify(await api("/api/export"), null, 2)], { type: "application/json" }));
  h("a", { href, download: "yuno-export.json" }).click();
  setTimeout(URL.revokeObjectURL, 60_000, href);
  toast("Your export is downloading.");
});

function showShortcuts() {
  const rows = [
    ["Search and commands", "Ctrl K"], ["New conversation", "Ctrl Shift O"], ["Show or hide the sidebar", "Ctrl \\"],
    ["Send", "Enter"], ["New line", "Shift Enter"], ["Stop the reply", "Esc"],
  ];
  const node = h("dialog", { class: "dialog", "aria-labelledby": "shortcuts-title" },
    h("h2", { id: "shortcuts-title" }, "Keyboard shortcuts"),
    h("ul", { class: "shortcuts" }, rows.map(([what, keys]) => h("li", {}, what,
      h("span", {}, keys.split(" ").flatMap((k) => [h("kbd", {}, k), " "]))))),
    h("div", { class: "actions" }, button("Close", () => node.close())));
  openDialog(node);
}

const isTyping = (node) => node.closest?.("input, textarea, select, [contenteditable]");
addEventListener("keydown", (event) => {
  if (!ready || event.defaultPrevented || event.isComposing || event.altKey) return;
  const command = event.ctrlKey || event.metaKey;
  const key = event.key.toLowerCase();
  if (command && key === "k") search();
  else if (document.querySelector("dialog[open]")) return;
  else if (command && event.shiftKey && key === "o") newConversation();
  else if (command && key === "\\") toggleSide();
  else if (command || isTyping(event.target)) return;
  else if (key === "escape" && shown === "chat") stop();
  else return;
  event.preventDefault();
});

const themeItems = () => ["Light", "Dark", "System"].map((label) => ({
  label, checked: theme.get() === label.toLowerCase(), onclick: () => theme.set(label.toLowerCase()) }));

function accountMenu(event) {
  if (!ready) return;
  openMenu(event.currentTarget, "Workspace menu", [
    { heading: "Appearance" }, ...themeItems(), { line: true },
    { label: "Export your data", icon: "download", onclick: exportData },
    { label: "Keyboard shortcuts", icon: "keyboard", onclick: showShortcuts },
    { label: "Settings", icon: "sliders", onclick: () => go("settings") },
  ]);
}

const openCount = h("span", { class: "end count num" });
const recent = h("ul", { class: "side-recent-list" });
const pinnedList = h("ul", { class: "side-recent-list", "aria-labelledby": "pinned-title" });
const pinnedTitle = h("p", { class: "side-title", id: "pinned-title" }, "Pinned");
const recentTitle = h("p", { class: "side-title", id: "recent-title" }, "Recent");
recent.setAttribute("aria-labelledby", "recent-title");
const who = h("span", { class: "who" });
const monogram = h("span", { class: "monogram", "aria-hidden": "true" });
const sideLink = (path) => h("a", { class: "side-row", href: `#/${path}`, "data-page": path || "home" },
  icon(PAGES[path][1]), PAGES[path][0], path === "reminders" && openCount);
$("side").append(h("div", { class: "side-inner" },
  h("div", { class: "side-top" },
    h("a", { class: "brand", href: "#/" }, h("img", { src: "/static/favicon.svg", alt: "" }), "YUNO"),
    iconButton("sidebar", "Hide the sidebar", () => toggleSide(true), { keys: "Ctrl \\" })),
  h("nav", { "aria-label": "Workspace" },
    h("button", { type: "button", class: "side-row", onclick: search }, icon("search"), "Search", h("span", { class: "end" }, "Ctrl K")),
    h("button", { type: "button", class: "side-row", onclick: newConversation }, icon("compose"), "New conversation"),
    ["", "conversations", "memory", "reminders", "activity"].map(sideLink)),
  h("nav", { class: "side-recent scrolls", "aria-label": "Your conversations" }, pinnedTitle, pinnedList, recentTitle, recent),
  h("div", { class: "side-foot" }, sideLink("settings"),
    h("button", { type: "button", class: "side-row account", "aria-haspopup": "menu", "aria-expanded": "false", onclick: accountMenu }, monogram, who, icon("down")))));

// --- The sidebar's width ---

const SIDE = { min: 200, standard: 248, max: 400 };
const resizer = h("div", { class: "resizer", role: "separator", tabindex: "0", "aria-orientation": "vertical", "aria-label": "Sidebar width",
  "aria-valuemin": SIDE.min, "aria-valuemax": SIDE.max, "aria-controls": "side" });
let wantedSide; // may be more than a small window can give
const sideWidth = () => Number(resizer.getAttribute("aria-valuenow"));
function setSideWidth(px, keep = true) {
  wantedSide = Number(px) || SIDE.standard;
  const max = Math.min(SIDE.max, Math.max(SIDE.min, Math.round(innerWidth * 0.4)));
  const width = Math.round(Math.min(max, Math.max(SIDE.min, wantedSide)));
  resizer.setAttribute("aria-valuemax", max);
  document.documentElement.style.setProperty("--side-width", `${width}px`);
  resizer.setAttribute("aria-valuenow", width);
  if (keep) store("localStorage", "yuno.side.width", width);
  if (keep && ready) draw();
}
resizer.addEventListener("pointerdown", (event) => {
  if (event.button) return;
  event.preventDefault();
  resizer.setPointerCapture(event.pointerId);
  $("app").classList.add("is-resizing");
});
resizer.addEventListener("pointermove", (event) => { if (resizer.hasPointerCapture(event.pointerId)) setSideWidth(event.clientX, false); });
resizer.addEventListener("lostpointercapture", () => { $("app").classList.remove("is-resizing"); setSideWidth(sideWidth()); });
resizer.addEventListener("dblclick", () => setSideWidth(SIDE.standard));
resizer.addEventListener("keydown", (event) => {
  const to = { ArrowLeft: sideWidth() - 16, ArrowRight: sideWidth() + 16, Home: SIDE.min, End: SIDE.max }[event.key];
  if (to === undefined) return;
  event.preventDefault();
  setSideWidth(to);
});
$("side").append(resizer);
setSideWidth(stored("localStorage", "yuno.side.width"), false);
addEventListener("resize", () => { setSideWidth(wantedSide, false); if (ready) draw(); });

const crumbs = h("nav", { class: "crumbs", "aria-label": "Where you are" });
const backLink = h("a", { class: "icon-button only-narrow", href: "#/conversations", "aria-label": "Back to conversations" }, icon("back"));
const showSide = iconButton("sidebar", "Show the sidebar", () => toggleSide(false), { id: "show-side", keys: "Ctrl \\" });
const settingsLink = h("a", { class: "icon-button only-narrow", href: "#/settings", "aria-label": "Settings" }, icon("sliders"));
const pinButton = iconButton("pin", "Pin conversation", () => pin(state.current));
$("topbar").append(showSide, backLink, crumbs, h("div", { class: "right" },
  iconButton("search", "Search", search, { class: "icon-button only-narrow" }),
  pinButton,
  iconButton("compose", "New conversation", newConversation, { id: "top-new", keys: "Ctrl Shift O" }),
  settingsLink));
$("tabs").append(...["", "conversations", "memory", "reminders", "activity"].map((path) =>
  h("a", { href: `#/${path}`, "data-page": path || "home" }, icon(PAGES[path][1]), h("span", {}, path === "conversations" ? "Chats" : PAGES[path][0]))));

function drawFrame() {
  $("app").classList.toggle("is-starting", !ready);
  const { page } = route();
  const current = state.list.find((c) => c.id === state.current);
  const title = page === "chat" ? current?.title || "New conversation" : PAGES[page === "home" ? "" : page][0];
  document.title = page === "home" ? "YUNO" : `${title} - YUNO`;
  keyed(crumbs, [
    ...(page === "chat" ? [{ key: "up", sig: "", build: () => h("span", {}, h("a", { href: "#/conversations" }, "Conversations"), h("span", { class: "sep", "aria-hidden": "true" }, "/")) }] : []),
    { key: "here", sig: title, build: () => h("span", { "aria-current": "page" }, title) },
  ]);
  const collapsed = $("app").classList.contains("no-side");
  showSide.className = `icon-button ${collapsed ? "only-wide" : ""}`;
  showSide.hidden = !collapsed;
  backLink.hidden = page !== "chat";
  $("top-new").hidden = page !== "chat";
  pinButton.hidden = page !== "chat" || !current?.title;
  const pinned = isPinned(state.current);
  pinButton.classList.toggle("is-on", pinned);
  pinButton.setAttribute("aria-label", pinned ? "Unpin conversation" : "Pin conversation");
  pinButton.dataset.tip = pinned ? "Unpin conversation" : "Pin conversation";
  settingsLink.hidden = page === "chat";
  $("tabs").hidden = page === "chat"; // the composer needs the room
  for (const link of document.querySelectorAll("[data-page]")) {
    if (link.dataset.page === page) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  const titled = state.list.filter((c) => c.title);
  const favourites = titled.filter((c) => isPinned(c.id));
  const others = titled.filter((c) => !isPinned(c.id));
  pinnedTitle.hidden = pinnedList.hidden = !favourites.length;
  recentTitle.hidden = !others.length;
  if (!ready) return;
  for (const [node, chats] of [[pinnedList, favourites], [recent, others.slice(0, 30)]]) keyed(node, chats.map((c) => ({
    key: c.id, sig: JSON.stringify([c.title, page === "chat" && c.id === state.current]),
    build: () => h("li", {}, h("a", {
      class: "side-row", href: `#/c/${c.id}`, "data-f": "open", "aria-current": page === "chat" && c.id === state.current ? "page" : null,
    }, c.title)),
  })));
  const open = state.reminders.filter((r) => ["scheduled", "delivering", "failed"].includes(r.status)).length;
  openCount.replaceChildren(...(open ? [String(open), h("span", { class: "visually-hidden" }, " open")] : []));
  const name = state.facts.find((f) => f.attribute === "name")?.value || "Your workspace";
  who.replaceChildren(h("span", {}, name), h("span", { class: "small" }, "On this browser"));
  monogram.textContent = [...name][0].toUpperCase();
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
  if (event.key === "yuno.deleted" && notice?.text !== GONE) startOver(GONE); // unless the server said so first
  if (event.key === "yuno.pins") { rereadPins(); draw(); }
  if (event.key === "yuno.side.width") setSideWidth(event.newValue, false);
  if (event.key === "yuno.theme") applyTheme(event.newValue || "light");
});

const markDone = (r) => attempt("The reminder was not marked done.", async () => {
  const answer = await control(`/api/reminders/${r.id}`, { op: "complete", expected_revision: r.revision });
  dispatch({ type: "workspace.updated", reminders: answer.reminders });
  toast("Reminder marked done.");
});

const narrow = matchMedia("(max-width: 719px), (max-height: 480px)");
narrow.addEventListener("change", () => { if (ready) draw(); });
function drawDue() {
  const gone = dismissed();
  const due = route().page === "reminders" ? [] : state.reminders.filter((r) => r.status === "delivered" && !gone.has(deliveryKey(r)));
  const shown = due.slice(0, narrow.matches ? 1 : 3); // in a small window the strip must leave room for the page
  const more = due.length - shown.length;
  const link = () => h("a", { class: "link", href: "#/reminders" }, `${more} more due`);
  $("due").hidden = !due.length;
  keyed($("due"), [
    ...shown.map((r) => [r, r.is_private ? "Private reminder" : r.title]).map(([r, name]) => ({
      key: deliveryKey(r),
      sig: JSON.stringify([r.title, r.is_private, state.settings.timezone, narrow.matches && more]),
      build: () => h("div", { class: "due-item", "data-testid": "due" }, icon(r.is_private ? "lock" : "bell"),
        h("p", {}, h("strong", {}, name), h("span", { class: "small" }, ` Due ${formatWhenInline(r.due_at, state.settings.timezone)}`),
          r.is_private && [" ", h("a", { class: "link", href: "#/reminders" }, "Show it")], narrow.matches && more > 0 && [" ", link()]),
        h("div", { class: "actions" },
          button("Mark done", () => markDone(r), { "aria-label": `Mark done: ${name}` }),
          button("Dismiss", () => dismiss(r), { kind: "quiet", "aria-label": `Dismiss: ${name}` }))),
    })),
    ...(more > 0 && !narrow.matches ? [{
      key: "more", sig: String(more),
      build: () => h("p", { class: "due-more" }, link()),
    }] : []),
  ]);
}

// --- Drawing ---

function banner(key, text, action, act) {
  return {
    key, sig: text,
    build: () => h("div", { class: "banner", role: "status" }, h("p", {}, text),
      button(action, act)),
  };
}

function drawBanners() {
  const items = [];
  if (ready && !online) items.push(banner("offline", "Connection lost. Reconnecting. You can keep writing.", "Reconnect now", () => socket.reconnect()));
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

/** Before there is a workspace to show: grey lines while it loads, or what went wrong. */
const skeleton = $("skeleton");
let failure = null;
function drawStart() {
  if (!startProblem) return $("main").replaceChildren(skeleton);
  if (failure?.text === startProblem && failure.node.isConnected) return;
  failure = { text: startProblem, node: h("div", { class: "view page", role: "alert" },
    pageHead("YUNO did not start", `${startProblem} Check that YUNO is running on this computer, then try again.`),
    h("div", { class: "actions start-actions" }, button("Try again", start, { kind: "primary", icon: "retry" }))) };
  $("main").replaceChildren(failure.node);
}

function draw() {
  drawBanners();
  drawFrame();
  if (!ready) return drawStart();
  drawDue();
  if (shown) view(shown).draw();
  placeToast(); // a strip above the page may have come or gone
}

// --- Start ---

startTooltips();
paintBrowser();
$("skip").addEventListener("click", (event) => { event.preventDefault(); $("main").focus(); });
if (stored("localStorage", "yuno.side") === "hidden") toggleSide(true);
draw();
start();
