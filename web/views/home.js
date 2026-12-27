/* Home: say something, or pick up where you left off. Shows only what the workspace really holds. */

import { latestChanges } from "../changes.js";
import { createComposer } from "../composer.js";
import { h, icon, keyed } from "../dom.js";
import { readDraft, saveDraft } from "../drafts.js";
import { formatWhen, toInput } from "../time.js";
import { factLabel } from "../transcript.js";
import { section } from "../ui.js";

export const EXAMPLES = [
  "Remind me tomorrow at 5 pm to call Nisha",
  "Remember that I prefer short answers",
  "Help me plan a two-hour study session",
];

const more = (page, label) => h("a", { class: "link small", href: `#/${page}` }, label);

export function starters(fill) {
  return h("ul", { class: "starters" }, EXAMPLES.map((text) => h("li", {},
    h("button", { type: "button", class: "row-link", onclick: () => fill(text) }, icon("chat"), h("span", { class: "grow" }, text)))));
}

function greeting({ facts, settings }) {
  const hour = Number(toInput(Date.now(), settings.timezone).slice(11, 13));
  const part = hour >= 4 && hour < 12 ? "Good morning" : hour >= 12 && hour < 17 ? "Good afternoon" : "Good evening";
  const name = facts.find((f) => f.attribute === "name")?.value;
  return name ? `${part}, ${name}` : part;
}

/** What can answer right now, from the server's own health check. */
function agentLine({ models, settings }, online) {
  const cloud = !settings.cloud_enabled ? "Cloud models are off"
    : models.cloud.ok ? "Cloud models are allowed" : "Cloud models are allowed but not set up";
  return [
    h("span", { class: `dot ${models.local.ok && online ? "dot-good" : "dot-bad"}` }),
    h("span", {}, !online ? "Not connected to YUNO" : models.local.ok ? `${models.local.model} is ready on this device` : models.local.detail),
    h("span", { "aria-hidden": "true" }, "·"),
    h("a", { class: "link", href: "#/settings" }, cloud),
  ];
}

export function homeView({ state, online, startConversation }) {
  const title = h("h1", { tabindex: "-1" });
  const composer = createComposer({
    onSend: startConversation, onStop: () => {}, onChange: (draft) => saveDraft("home", draft),
  });
  composer.load(readDraft("home"));
  const agent = h("p", { class: "agent-line" });
  const first = section("Try one of these", {}, starters(composer.fill));
  const recentList = h("ul", { class: "list" });
  const recent = section("Recent conversations", { action: more("conversations", "See all") }, recentList);
  const changeList = h("ul", { class: "list" });
  const changes = section("Recent changes", { action: more("activity", "All activity") }, changeList);
  const left = h("div", {}, recent.node, changes.node);
  const dueList = h("ul", { class: "list" });
  const noDue = h("p", { class: "empty" }, "Nothing scheduled. Ask YUNO to remind you of something.");
  const due = section("Coming up", { action: more("reminders", "All reminders") }, dueList, noDue);
  const factList = h("ul", { class: "list" });
  const noFacts = h("p", { class: "empty" }, "Nothing saved yet. Tell YUNO something about yourself, for example \"I live in Pune\".");
  const memory = section("Memory", { count: true, action: more("memory", "All memory") }, factList, noFacts);
  const node = h("div", { class: "page home stagger" },
    h("header", { class: "page-head" }, title), h("div", {}, composer.node, agent), first.node,
    h("div", { class: "home-grid" }, left, h("div", {}, due.node, memory.node)));

  function draw() {
    const s = state();
    const { timezone } = s.settings;
    title.textContent = greeting(s);
    agent.replaceChildren(...agentLine(s, online()));
    const chats = s.list.filter((c) => c.title);
    first.node.hidden = chats.length > 0;
    recent.node.hidden = !chats.length;
    const changed = latestChanges(s).slice(0, 4);
    changes.node.hidden = !changed.length;
    left.hidden = !chats.length && !changed.length;
    keyed(changeList, changed.map((c) => ({
      key: c.key, sig: JSON.stringify([c.words, c.title, formatWhen(c.at, timezone)]),
      build: () => h("li", {}, h("a", { class: "row-link two-lines", href: `#/${c.page}` }, icon(c.icon),
        h("span", { class: "grow" }, h("span", {}, c.title), " ", h("span", { class: "small" }, c.words)), h("span", { class: "end num" }, formatWhen(c.at, timezone)))),
    })));
    keyed(recentList, chats.slice(0, 6).map((c) => ({
      key: c.id, sig: JSON.stringify([c.title, c.last_at, timezone]),
      build: () => h("li", {}, h("a", { class: "row-link", href: `#/c/${c.id}` }, icon("chat"),
        h("span", { class: "grow" }, c.title), h("span", { class: "end num" }, formatWhen(c.last_at, timezone)))),
    })));
    const open = s.reminders.filter((r) => ["scheduled", "delivering", "failed"].includes(r.status));
    noDue.hidden = open.length > 0;
    keyed(dueList, open.slice(0, 4).map((r) => ({
      key: r.id, sig: JSON.stringify([r.title, r.is_private, r.due_at, r.status, timezone]),
      build: () => h("li", {}, h("a", { class: "row-link", href: "#/reminders" }, icon("bell"),
        h("span", { class: "grow" }, r.is_private ? "Private reminder" : r.title),
        h("span", { class: r.status === "failed" ? "end error" : "end num" }, r.status === "failed" ? "Not delivered" : formatWhen(r.due_at, timezone)))),
    })));
    memory.setCount(s.facts.length || "");
    noFacts.hidden = s.facts.length > 0;
    keyed(factList, s.facts.toSorted((a, b) => b.created_at - a.created_at).slice(0, 4).map((f) => ({
      key: `${f.attribute}:${f.topic}`, sig: JSON.stringify([f.value, f.is_private]),
      build: () => h("li", { class: "fact-line" }, h("span", { class: "key" }, factLabel(f)),
        f.is_private // others may see this page over your shoulder
          ? h("span", { class: "mark small" }, icon("lock"), "Private, shown on the memory page") : h("span", { class: "value" }, f.value)),
    })));
  }
  return { node, draw, focus: () => composer.input.focus({ preventScroll: true }), composer };
}
